-- =====================================================================
-- PrintGest — REPARENTING dos clientes para a matriz da empresa correta
-- =====================================================================
-- PROJETO : nameless-wind-76828025 (printg)
-- BRANCH : br-floral-pond-b54nvxxc (production)
--
-- CONTEXTO
--   O banco Neon é compartilhado por várias gráficas (tenants). Os 8
--   clientes cadastrados apontavam para filiais da EMPRESA DEMO (id 1):
--     filial 1 (Matriz), 2 (Filial 2) e 3 (Filial 3).
--   Resultado: a Kurosaki (empresa 2 / filial 5) e a Gráfica 32667694000101
--   (empresa 3 / filial 4) não enxergavam nenhum cliente.
--
-- MAPA DE FILIAIS
--   filial 1,2,3 → empresa 1 = Gráfica Demo Ltda      (11111111000111)  [origem]
--   filial 5    → empresa 2 = Gráfica Kurosaki        (01941569000114)  [destino]
--   filial 4    → empresa 3 = Gráfica 32667694000101  (32667694000101)  [destino]
--
-- ESTE ARQUIVO FOI EXECUTADO em 2026-12-03 (Passos 0, 1 e 2), com
-- autorização explícita do usuário.
--   Branch de backup: br-lingering-silence-b57ooptt
--                     ("backup-pre-reparenting-2026-12-03", snapshot do
--                      production em LSN 0/43C4BA0) — ponto de retorno.
--   Passo 3 (cadastros órfãos) NÃO foi executado: aguarda decisão de
--   negócio (ver anotações abaixo).
-- =====================================================================


-- ---------------------------------------------------------------------
-- PASSO 0 — BACKUP (criar branch cópia antes de qualquer UPDATE)
-- ---------------------------------------------------------------------
--   create_branch(
--     project_id = "nameless-wind-76828025",
--     parent_id  = "br-floral-pond-b54nvxxc",
--     name       = "backup-pre-reparenting-2026-12-03",
--   )
--   (branch criado = snapshot point-in-time do production)


-- ---------------------------------------------------------------------
-- PASSO 1 — CLIENTES (requisito explícito do usuário)
-- ---------------------------------------------------------------------
-- Clientes da Kurosaki (1,2,3,5,6,7,8) → matriz da Kurosaki (filial 5).
BEGIN;
UPDATE cliente SET filial_id = 5 WHERE id IN (1, 2, 3, 5, 6, 7, 8);
-- Cliente "teste" (4) → matriz da Gráfica 32667694000101 (filial 4).
UPDATE cliente SET filial_id = 4 WHERE id = 4;
COMMIT;

-- Conferência:
--   SELECT id, nome_razao, filial_id FROM cliente ORDER BY id;
--   esperado: 1,2,3,5,6,7,8 -> 5 ; 4 -> 4


-- ---------------------------------------------------------------------
-- PASSO 2 — REGISTROS QUE APONTAM PARA ESSES CLIENTES
--           (sem isso, a O.S./venda ficaria na filial antiga e o vínculo
--            cliente -> pedido quebraria: a tela filtra por filial)
-- ---------------------------------------------------------------------
BEGIN;
-- Ordens de serviço / orçamentos: acompanham o cliente.
UPDATE ordem_servico SET filial_id = 5 WHERE cliente_id IN (1, 2, 3, 5, 6, 7, 8);
UPDATE ordem_servico SET filial_id = 4 WHERE cliente_id = 4;

-- Venda de balcão: acompanham o cliente.
UPDATE venda_balcao SET filial_id = 5 WHERE cliente_id IN (1, 2, 3, 5, 6, 7, 8);
UPDATE venda_balcao SET filial_id = 4 WHERE cliente_id = 4;

-- Itens vinculados a O.S. movida (os_item_consumo / os_terceirizado /
-- cartao / arte_versao carregam o próprio filial_id).
UPDATE os_item_consumo i
   SET filial_id = 5
  FROM ordem_servico o
 WHERE i.ordem_servico_item_id IN (
         SELECT osi.id FROM ordem_servico_item osi
          JOIN ordem_servico o2 ON o2.id = osi.ordem_servico_id
         WHERE o2.filial_id = 5);
UPDATE os_item_consumo i
   SET filial_id = 4
  FROM ordem_servico o
 WHERE i.ordem_servico_item_id IN (
         SELECT osi.id FROM ordem_servico_item osi
          JOIN ordem_servico o2 ON o2.id = osi.ordem_servico_id
         WHERE o2.filial_id = 4);

UPDATE os_terceirizado SET filial_id = 5 WHERE os_id IN (SELECT id FROM ordem_servico WHERE filial_id = 5);
UPDATE os_terceirizado SET filial_id = 4 WHERE os_id IN (SELECT id FROM ordem_servico WHERE filial_id = 4);

UPDATE cartao SET filial_id = 5 WHERE ordem_servico_id IN (SELECT id FROM ordem_servico WHERE filial_id = 5);
UPDATE cartao SET filial_id = 4 WHERE ordem_servico_id IN (SELECT id FROM ordem_servico WHERE filial_id = 4);

UPDATE arte_versao SET filial_id = 5 WHERE os_id IN (SELECT id FROM ordem_servico WHERE filial_id = 5);
UPDATE arte_versao SET filial_id = 4 WHERE os_id IN (SELECT id FROM ordem_servico WHERE filial_id = 4);

UPDATE arte_aprovacao a SET filial_id = 5
  WHERE a.versao_id IN (SELECT v.id FROM arte_versao v WHERE v.filial_id = 5);
UPDATE arte_aprovacao a SET filial_id = 4
  WHERE a.versao_id IN (SELECT v.id FROM arte_versao v WHERE v.filial_id = 4);

UPDATE link_publico SET filial_id = 5 WHERE os_id IN (SELECT id FROM ordem_servico WHERE filial_id = 5);
UPDATE link_publico SET filial_id = 4 WHERE os_id IN (SELECT id FROM ordem_servico WHERE filial_id = 4);
COMMIT;


-- ---------------------------------------------------------------------
-- PASSO 3 — DECISÃO DE NEGÓCIO (NÃO executar sem confirmação)
--           Cadastros que NÃO apontam para cliente, mas ficaram presos nas
--           filiais da demo. Precisam de decisão do usuário.
-- ---------------------------------------------------------------------
-- (a) PRODUTOS — 8 produtos nas filiais demo (1,2,3):
--       id 1 "Impressão preto e branco" (f1)  -> Kurosaki? (ela já tem o
--           produto 12 "Impressão Preto e Branco" na filial 5)
--       id 2 "Colop 10", 3 "Pasta com Bolsa", 5 "Impressão Sulfite A4 PB",
--          6 "Impressão panfleto", 7 "Banner Vertical 50x70cm",
--          8 "Impressão Sulfite A4 Colorido" (f2) -> Kurosaki
--       id 4 "Cartão de visita" (f3)            -> Gráfica 32667694000101
--
-- (b) FORNECEDORES — 1 "Futura IM" e 2 "Évora" (f2) -> Kurosaki;
--                       3 "Évora" (f3) -> Gráfica 32667694000101
--
-- (c) PRODUTO_CATEGORIA — 3 categorias nas filiais demo.
--
-- (d) FUNCIONÁRIO — 1 "Renan Silva" (f1, usuário 2) -> Kurosaki?
--       (a Kurosaki já tem o funcionário 2 "Renan", usuário 9)
--
-- (e) USUÁRIOS — 6 usuários nas filiais demo:
--       f1: 1 admin, 2 renan.silva Operador
--       f2: 3 admin, 5 sarah Caixa, 6 fernando.alencar Operador
--       f3: 4 admin
--     (a Kurosaki já tem 8 admin e 9 renan.silva na filial 5;
--      a Gráfica 3 tem 7 admin na filial 4)
--     ATENÇÃO: o login "renan.silva" (usuários 2 e 9) e "admin" (vários)
--     ficariam AMBÍGUOS entre filiais — o login do gestor exige unicidade.
--
-- (f) QUADRO/CARTÕES — 3 quadros e 2 cartões nas filiais demo.
--
-- (g) CAIXA — 11 sessões de caixa e 29 eventos de sync (evento_sync) nas
--       filiais demo: histórico de operação da demo (não é dado de cliente).
--
-- (h) VENDAS AVULSAS (sem cliente_id) — 6 vendas nas filiais demo:
--       id  6 (f3, "Teste",              80,00)
--       id  7 (f2, "Arlete Passos",       1,00)  ← nome igual ao cliente 8
--       id  8 (f2, "Arlete Passos",      14,00)  ← nome igual ao cliente 8
--       id  9 (f2, "Juliana Malafaia",    0,00)
--       id 11 (f2, "renan",              10,00)  ← nome do funcionário
--       id 12 (f3, sem nome,            120,00)
--     Sugestão: 7 e 8 → Kurosaki (mesmo nome do cliente 8, já reparentado);
--     6 e 12 (filial 3, junto das O.S. do cliente 4 "teste") → Gráfica
--     32667694000101 (filial 4); 9 e 11 → dado de teste da demo (ficar).
--     PRECISA DE CONFIRMAÇÃO DO USUÁRIO antes de mover.
--
-- (i) O.S. / VENDAS com cliente → já cobertas no PASSO 2:
--       O.S. 1,2,3,4,9 (f3, cliente 4 "teste")  → filial 4
--       O.S. 5,6 (f2, cliente 5), 7,8 (f2, cliente 6) → filial 5
--       Vendas 1,2 (c1), 3,4 (c2), 5 (c3), 10 (c8) → filial 5


-- ---------------------------------------------------------------------
-- VERIFICAÇÃO FINAL (após aplicar) — RESULTADO OBTIDO EM 2026-12-03
-- ---------------------------------------------------------------------
--   Clientes (8/8 na empresa correta):
--     1,2,3,5,6,7,8 -> filial 5 (Kurosaki, 01941569000114)
--     4 ("teste")   -> filial 4 (Gráfica 32667694000101, 32667694000101)
--   Documentos:
--     O.S. 1,2,3,4,9 -> filial 4 ; O.S. 5,6,7,8 -> filial 5
--     Vendas 1,2,3,4,5,10 -> filial 5
--   Derivados: os_terceirizado 1 na filial 4 + 1 na filial 5 (OK).
--     os_item_consumo / arte_versao / arte_aprovacao / link_publico: vazios.
--     cartao 1,2: sem `ordem_servico_id` (não vinculados) -> seguiram na
--     filial 3 (demo) — correto, não têm documento de origem.
--
--   O que FICOU nas filiais da demo (filiais 1,2,3) — PASSO 3 pendente:
--     f1: 1 produto, 1 funcionario, 1 quadro, 2 usuarios, 1 caixa
--     f2: 6 produtos, 2 fornecedores, 1 quadro, 3 usuarios, 7 caixas,
--         24 eventos_sync, 4 vendas avulsas (7, 8, 9, 11)
--     f3: 1 produto, 1 fornecedor, 1 quadro, 1 usuario, 3 caixas,
--         5 eventos_sync, 2 cartoes, 2 vendas avulsas (6, 12)
--
--   Consulta de conferência (reutilizável):
--   SELECT c.id, c.nome_razao, c.filial_id, f.empresa_id, e.cnpj
--     FROM cliente c JOIN filial f ON f.id = c.filial_id
--     JOIN empresa e ON e.id = f.empresa_id ORDER BY c.id;
--
--   -- A Kurosaki (filial 5) enxerga 7 clientes; a Gráfica 3 (filial 4), 1:
--   SELECT f.id AS filial, count(c.id) AS clientes
--     FROM filial f LEFT JOIN cliente c ON c.filial_id = f.id
--    WHERE f.id IN (4,5) GROUP BY f.id;
