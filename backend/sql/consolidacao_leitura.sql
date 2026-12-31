-- Consolidação de LEITURA no Neon (PRD v3.3 §5.3/§5.6)
-- Aplicar DEPOIS de consolidacao_neon.sql, no banco consolidado.
-- Validado em 2026-11-17 na branch isolada `sync-agent-teste`.
-- P1 (0.6.24): mestre/resolução ganham empresa_id/filial_id + RLS FORCE;
-- a view de vendas ignora canceladas (evento de cancelamento posterior).

-- Cadastros mestres publicados pela MATRIZ (RF-FL-03). Chave natural:
-- entidade ('mestre:produto', 'mestre:fornecedor') + código/cnpj.
CREATE TABLE IF NOT EXISTS consolidado.mestre (
    entidade text NOT NULL,
    chave text NOT NULL,
    versao bigint NOT NULL,
    payload jsonb NOT NULL,
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (entidade, chave)
);
ALTER TABLE consolidado.mestre ADD COLUMN IF NOT EXISTS empresa_id bigint;
ALTER TABLE consolidado.mestre ADD COLUMN IF NOT EXISTS filial_id bigint;

-- O trigger abaixo lê NEW.empresa_id: garante a coluna mesmo se este
-- script rodar num consolidado antigo (sem o ALTER do consolidacao_neon.sql).
ALTER TABLE consolidado.evento_sync ADD COLUMN IF NOT EXISTS empresa_id bigint;

-- A cada evento enviado, atualiza o mestre se a versão for maior
-- (a filial aplica por `versao`, RF-SY-05).
CREATE OR REPLACE FUNCTION consolidado.aplicar_mestre() RETURNS trigger AS $$
BEGIN
    IF NEW.entidade LIKE 'mestre:%' AND NULLIF(NEW.payload->>'chave', '') IS NOT NULL THEN
        INSERT INTO consolidado.mestre
            (entidade, chave, versao, payload, atualizado_em, empresa_id, filial_id)
        VALUES
            (NEW.entidade, NEW.payload->>'chave', NEW.seq, NEW.payload, NEW.criado_em,
             NEW.empresa_id, NEW.filial_id)
        ON CONFLICT (entidade, chave) DO UPDATE
            SET versao = EXCLUDED.versao,
                payload = EXCLUDED.payload,
                atualizado_em = EXCLUDED.atualizado_em,
                empresa_id = EXCLUDED.empresa_id,
                filial_id = EXCLUDED.filial_id
            WHERE EXCLUDED.versao > consolidado.mestre.versao;
    END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_aplicar_mestre ON consolidado.evento_sync;
CREATE TRIGGER trg_aplicar_mestre
    AFTER INSERT ON consolidado.evento_sync
    FOR EACH ROW EXECUTE FUNCTION consolidado.aplicar_mestre();

-- RLS do mestre: o tenant lê os seus (empresa) ou os da própria filial;
-- linhas legadas sem empresa_id/filial_id são de leitura transitória.
ALTER TABLE consolidado.mestre ENABLE ROW LEVEL SECURITY;
ALTER TABLE consolidado.mestre FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS mestre_tenant ON consolidado.mestre;
CREATE POLICY mestre_tenant ON consolidado.mestre
    USING (
        empresa_id IS NULL
        OR empresa_id = NULLIF(current_setting('app.empresa_id', true), '')::bigint
        OR filial_id = NULLIF(current_setting('app.filial_id', true), '')::bigint
    );

-- Resolução da fila de conflitos de clientes (RF-FL-04): a Gerente da matriz
-- escolhe qual registro prevalece. A resolução também vive no Neon para que
-- todas as filiais a vejam.
CREATE TABLE IF NOT EXISTS consolidado.cliente_conflito_resolucao (
    documento text PRIMARY KEY,
    filial_escolhida bigint NOT NULL,
    uuid_escolhido text NOT NULL,
    resolvido_por bigint,
    payload jsonb,  -- dados do cliente escolhido, para a filial "descer"
    resolvido_em timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE consolidado.cliente_conflito_resolucao
    ADD COLUMN IF NOT EXISTS empresa_id bigint;
ALTER TABLE consolidado.cliente_conflito_resolucao
    ADD COLUMN IF NOT EXISTS payload jsonb;
ALTER TABLE consolidado.cliente_conflito_resolucao ENABLE ROW LEVEL SECURITY;
ALTER TABLE consolidado.cliente_conflito_resolucao FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS conflito_tenant ON consolidado.cliente_conflito_resolucao;
CREATE POLICY conflito_tenant ON consolidado.cliente_conflito_resolucao
    USING (
        empresa_id IS NULL
        OR empresa_id = NULLIF(current_setting('app.empresa_id', true), '')::bigint
        OR filial_escolhida = NULLIF(current_setting('app.filial_id', true), '')::bigint
    );

-- Relatórios consolidados derivam dos eventos imutáveis (RF-SY-04).
-- Cancelada (evento posterior com status CANCELADO) não conta nem soma.
-- security_invoker (RLS do chamador) existe só no PG 15+; no PG 14 a
-- opção é desconhecida e o script inteiro falha. Cria sem a opção e
-- liga em seguida onde o servidor suporta (Neon/PG embarcado são 16+).
CREATE OR REPLACE VIEW consolidado.vw_vendas AS
SELECT
    e.filial_id,
    e.entidade_id,
    (e.payload->>'numero')::bigint AS numero,
    (e.payload->>'valor_total')::numeric(14,2) AS valor_total,
    (e.payload->>'data_venda')::date AS data_venda,
    e.criado_em
FROM consolidado.evento_sync e
WHERE e.entidade = 'venda_balcao'
  AND e.payload ? 'valor_total'
  AND NOT EXISTS (
      SELECT 1 FROM consolidado.evento_sync c
      WHERE c.filial_id = e.filial_id
        AND c.entidade_id = e.entidade_id
        AND c.seq > e.seq
        AND c.payload->>'status' = 'CANCELADO'
  );

DO $$
BEGIN
    IF current_setting('server_version_num')::int >= 150000 THEN
        EXECUTE 'ALTER VIEW consolidado.vw_vendas SET (security_invoker = true)';
    END IF;
END $$;
