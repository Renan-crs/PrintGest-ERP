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
-- ESTE ARQUIVO FOI EXECUTADO em 2026-12-03 (Passos 0, 1 e 2) e em
-- 2026-12-06 (Passo 3), sempre com autorização explícita do usuário.
--   Branch de backup (03/12): br-lingering-silence-b57ooptt
--                     ("backup-pre-reparenting-2026-12-03", snapshot do
--                      production em LSN 0/43C4BA0) — ponto de retorno dos
--                      Passos 1 e 2.
--   Branch de backup (06/12): br-sparkling-butterfly-b5slyfcx
--                     ("backup-pre-passo3-2026-12-06", snapshot do
--                      production em LSN 0/4523278) — ponto de retorno do
--                      Passo 3.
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
-- PASSO 3 — CADASTROS ÓRFÃOS — EXECUTADO EM 2026-12-06
--           Executado com autorização explícita do usuário, após branch
--           de backup (br-sparkling-butterfly-b5slyfcx) validado.
--
-- DECISÕES DO USUÁRIO (2026-12-06, 3 perguntas respondidas)
--   1) Escopo: "Só as 4 vendas com vínculo" — mover apenas as vendas
--      avulsas que têm vínculo com cliente/O.S. já reparentados.
--      Catálogo, fornecedores, categorias, quadros, cartões, funcionário,
--      caixas e eventos_sync FICAM na Demo.
--   2) Usuários: "Manter 1 admin na f1, desativar os da f2/f3" —
--      desativar (ativo=false) os admins das filiais 2 e 3 (ids 3 e 4),
--      que já eram inalcançáveis pelo login (o tenant resolve o login
--      pelo menor id). Desativar em vez de excluir preserva o histórico
--      das caixas abertas por eles (caixas 3-11 referenciam usuario_id
--      3, 4 e 5).
--   3) Catálogo duplicado: "Mover tudo e renomear o duplicado" — política
--      registrada para o caso de o catálogo ser movido futuramente.
--      INOCUUA NESTA EXECUÇÃO: a decisão 1 decidiu NÃO mover catálogo,
--      então nenhum produto/categoria foi renomeado.
--
-- (a) PRODUTOS — 8 produtos nas filiais demo (1,2,3): NÃO MOVIDOS.
--       id 1 "Impressão preto e branco" (f1)
--       id 2 "Colop 10", 3 "Pasta com Bolsa", 5 "Impressão Sulfite A4 PB",
--          6 "Impressão panfleto", 7 "Banner Vertical 50x70cm",
--          8 "Impressão Sulfite A4 Colorido" (f2)
--       id 4 "Cartão de visita" (f3)
--       (a Kurosaki já tem o produto 12 "Impressão Preto e Branco" na f5)
-- (b) FORNECEDORES — 1 "Futura IM" e 2 "Évora" (f2), 3 "Évora" (f3):
--       NÃO MOVIDOS.
-- (c) PRODUTO_CATEGORIA — 3 categorias nas filiais demo: NÃO MOVIDAS.
-- (d) FUNCIONÁRIO — 1 "Renan Silva" (f1, usuário 2): NÃO MOVIDO
--       (a Kurosaki já tem o funcionário 2 "Renan", usuário 9).
-- (e) USUÁRIOS — f1: 1 admin, 2 renan.silva Operador (mantidos ativos);
--       f2: 3 admin (DESATIVADO), 5 sarah Caixa, 6 fernando.alencar
--       Operador (mantidos ativos); f3: 4 admin (DESATIVADO).
-- (f) QUADRO/CARTÕES — 3 quadros e 2 cartões nas filiais demo: NÃO MOVIDOS.
-- (g) CAIXA / eventos_sync — histórico de operação da demo: NÃO MOVIDOS.
-- (h) VENDAS AVULSAS (sem cliente_id) — 6 vendas nas filiais demo:
--       id  6 (f3, "Teste",              80,00)  -> filial 4  [MOVIDA]
--       id  7 (f2, "Arlete Passos",       1,00)  -> filial 5  [MOVIDA]
--       id  8 (f2, "Arlete Passos",      14,00)  -> filial 5  [MOVIDA]
--       id  9 (f2, "Juliana Malafaia",    0,00)  -> fica na f2 (teste)
--       id 11 (f2, "renan",              10,00)  -> fica na f2 (teste)
--       id 12 (f3, sem nome,            120,00)  -> filial 4  [MOVIDA]
-- (i) O.S. / VENDAS com cliente → já cobertas no PASSO 2.

-- SQL EXECUTADO (uma transação):
BEGIN;
-- As 4 vendas avulsas com vínculo de cliente/O.S.
UPDATE venda_balcao SET filial_id = 5 WHERE id IN (7, 8);
UPDATE venda_balcao SET filial_id = 4 WHERE id IN (6, 12);

-- O item 13 (venda 12) apontava para o produto 4 "Cartão de visita", da
-- filial 3 (Demo). A Gráfica 3 não enxerga esse produto: o desktop resolve
-- o nome pelo cache local da filial e cairia em "—". Preserva a descrição
-- e elimina o vínculo cross-filial.
UPDATE venda_balcao_item
   SET produto_id = NULL, descricao_avulsa = 'Cartão de visita'
 WHERE id = 13;

-- Admins da Demo inalcançáveis pelo login -> desativados (não excluídos).
UPDATE usuario SET ativo = false WHERE id IN (3, 4);
COMMIT;

-- IMPACTO VERIFICADO ANTES DE EXECUTAR:
--   * Nenhuma linha em movimento_estoque/produto_estoque nas filiais 1,2,3
--     -> o reparenting das vendas não mexe em estoque.
--   * O produto 4 tinha controla_estoque=false -> sem impacto de saldo.
--   * venda_balcao_item e movimento_caixa não têm filial_id: a listagem
--     filtra só por VendaBalcao.filial_id (backend/app/services/
--     venda_service.py:655) — por isso mover a venda basta.
--   * venda_balcao.caixa_id continua apontando para as caixas da Demo
--     (4, 5, 6, 11): histórico preservado, sem FK quebrada.
--   * O item 13 foi o único com produto_id entre as 4 vendas movidas
--     (os itens 6,7,8,9 já eram descricao_avulsa).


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
--   O que FICOU nas filiais da demo (filiais 1,2,3) — APÓS o PASSO 3:
--     f1: 1 produto, 1 funcionario, 1 quadro, 2 usuarios (2 ativos), 1 caixa
--     f2: 6 produtos, 2 fornecedores, 1 quadro, 3 usuarios (2 ativos),
--         7 caixas, 24 eventos_sync, 2 vendas avulsas (9, 11)
--     f3: 1 produto, 1 fornecedor, 1 quadro, 1 usuario (0 ativos),
--         3 caixas, 5 eventos_sync, 2 cartoes
--
--   O que foi para as filiais de destino:
--     f4 (Gráfica 32667694000101): 1 cliente, 6 O.S., 2 vendas (6, 12),
--         1 quadro, 1 usuario, 1 pedido_compra, 1 os_terceirizado
--     f5 (Kurosaki): 7 clientes, 4 produtos, 4 O.S., 9 vendas (7, 8 e as
--         7 do Passo 2), 3 categorias, 2 quadros, 2 usuarios, 1 caixa,
--         9 eventos_sync, 1 produto_estoque, 1 os_terceirizado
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


-- ---------------------------------------------------------------------
-- VERIFICAÇÃO DO PASSO 3 — RESULTADO OBTIDO EM 2026-12-06
-- ---------------------------------------------------------------------
--   Vendas movidas (verificado no production após a transação):
--     id  6 -> filial 4  ("Teste",          80,00, status ok)
--     id  7 -> filial 5  ("Arlete Passos",   1,00, status ok)
--     id  8 -> filial 5  ("Arlete Passos",  14,00, status ok)
--     id 12 -> filial 4  (sem nome,        120,00, status ok)
--     id  9 -> filial 2  (mantida — dado de teste da demo)
--     id 11 -> filial 2  (mantida — dado de teste da demo)
--     Nenhum status alterado; caixa_id e operador_caixa preservados.
--
--   Itens das vendas movidas:
--     itens 6,7,8,9: já eram descricao_avulsa (produto_id nulo) — intocados
--     item 13 (venda 12): produto_id 4 -> NULL, descricao_avulsa = 'Cartão
--       de visita' (o produto 4 fica na filial 3 / Demo)
--
--   Usuários:
--     id 3 (admin, f2) -> ativo=false
--     id 4 (admin, f3) -> ativo=false
--     demais 7 usuarios ativos (ids 1, 2, 5, 6, 7, 8, 9)
--
--   Conferência reutilizável:
--   SELECT v.id, v.numero, v.filial_id, v.cliente_nome_avulso, v.valor_total
--     FROM venda_balcao v WHERE v.id IN (6,7,8,9,11,12) ORDER BY v.id;
--   SELECT id, login, filial_id, ativo FROM usuario ORDER BY id;
