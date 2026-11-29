# PRD v0.5.52 — Refinamento da Gestão de Estoque

> Status: **Publicado** em v0.5.52 (iniciado após v0.5.51)
> Escopo: backend (FastAPI), desktop (PySide6), testes. **Sem migration** — nenhuma
> coluna nova; apenas endpoints, filtros e serialização.
> Base: módulo Estoque já existente (consulta, movimentação manual, kardex,
> reposição, transferência entre filiais) — PRD v2.0 §1.3/§1.4, mockups 4.1–4.3.

---

## 1. UI/UX aprimorada na consulta (mockup 4.1)

### Backend
- `GET /v1/estoque` e `GET /v1/estoque/resumo` aceitam `status`:
  `critico` | `atencao` | `normal` (Literal validado pelo FastAPI → 422 se inválido).
- O filtro usa **exatamente as mesmas regras** de `estoque_service._status`:
  - `critico`: `saldo < mínimo`
  - `atencao`: `mínimo > 0 e mínimo <= saldo < mínimo × 1,5`
  - `normal`: `saldo >= mínimo × 1,5`
- `EstoqueResumoOut` ganha `atencao`, `normal` e `disponivel_total` (`saldo − reservado`),
  todos com default para não quebrar consumidores antigos.
- `categoria_id` já existia no serviço; agora é exposto na UI.

### Desktop
- Nova linha de filtros avançados: **Categoria** (combo carregado via `catalogos`)
  e **Status** (Todos / Crítico / Atenção / Normal) + botão "Limpar filtros".
- Filtros vão ao servidor (paginação sobre o conjunto filtrado) e entram na chave
  de cache do resumo — paginar não refaz `GET /resumo`.
- KPIs na barra de título: Itens, Avaliação, Bobinas, **Críticos**, **Atenção**.
- **Alerta proativo**: banner vermelho com contagem de itens abaixo do mínimo e
  saldo disponível total; botão "Ver críticos" aplica o filtro de severidade.
- Resumo e grade nunca discordam: ambos derivam da mesma função `_status`.

---

## 2. Fluxo completo de transferência entre filiais (PRD §5.6)

### Backend
- `GET /v1/estoque/filiais` (nível OPERADOR): filiais **ativas**, exceto a origem,
  com `id`, `nome`, `papel`. Evita depender de `/v1/plataforma/filiais` (Admin).
- `TransferenciaOut` passa a incluir `produto_nome`, `filial_origem_nome` e
  `filial_destino_nome`, resolvidos por `transferencia_service.para_out`.
- Listagem e respostas de escrita (enviar/receber/cancelar) usam a serialização
  enriquecida — a grade deixou de mostrar IDs crus.

### Desktop
- Combos de **Filial destino** e **Insumo** (catálogos em cache) substituem os
  campos de texto onde o usuário digitava IDs.
- Grade: Nº, Produto, Qtd, Destino, Estado, Enviado em.
- Confirmação explícita antes de **receber** (mostra origem/destino/quantidade) e
  antes de **cancelar** (aviso de estorno na origem).

---

## 3. Integração com Pedido de Compra (a partir da reposição)

### Backend
- `POST /v1/estoque/pedido-compra` com:
  ```json
  {
    "itens": [{"produto_id": 7, "quantidade": "6"}],
    "fornecedor_id": 3,
    "observacoes": "Reposição automática"
  }
  ```
- Regras:
  - `itens` com `min_length=1`, quantidade `> 0`;
  - valida **todos** os produtos da filial antes de gravar (evita pedido parcial);
  - valida fornecedor ativo **da mesma filial** (isolamento multi-tenant);
  - cria `PedidoCompra` em rascunho (`status=aberto`) + `PedidoCompraItem` com
    `valor_unitario = preco_custo` e `valor_total = quantidade × unitário`;
  - **não movimenta estoque** — pedido é intenção de compra; a baixa só ocorre
    no recebimento da mercadoria.
- Retorno: `pedido_id`, `numero`, `itens`, `valor_total`.

### Desktop
- "Emitir Pedido" (F9): gera pedido para o item selecionado usando a `sugestao`
  da reposição; diálogo escolhe fornecedor (ou "Nenhum — definir depois").
- "Pedido Consolidado" (F7): gera um único pedido com todos os itens com
  sugestão na página atual.
- Distinção explícita entre **cancelar diálogo** e **selecionar "Nenhum"** —
  este último ainda gera o rascunho.

---

## 4. Alertas proativos de estoque crítico

- Banner na consulta (item 1) com contagem e saldo disponível, com atalho para
  filtrar críticos.
- Dashboard já exibia "estoque abaixo do mínimo"; permanece como indicador
  global, agora coerente com o resumo detalhado da consulta.

---

## Validação

| Suíte | Resultado |
|-------|-----------|
| Backend `tests/test_estoque.py` | 16 passed |
| Backend completa | 549 passed |
| Desktop `tests/test_estoque.py` + `test_api.py` | 29 passed |
| Desktop completa | 588 passed, 4 xfailed (1 teste de relógio é flaky, passa isolado) |
| `ruff check --select F,E9` nos arquivos alterados | limpo |
| `ruff format` nos arquivos alterados | aplicado |

## Arquivos alterados

- `backend/app/schemas/estoque.py`
- `backend/app/services/estoque_service.py`
- `backend/app/services/transferencia_service.py`
- `backend/app/api/estoque.py`
- `backend/tests/test_estoque.py`
- `desktop/printgest/core/api.py`
- `desktop/printgest/ui/modulos/estoque.py`
- `desktop/tests/test_estoque.py`

## Próximos passos (fora deste incremento)

- Recebimento de pedido de compra com baixa de estoque e kardex
  (`pedido_compra_item.quantidade_recebida`).
- Reserva de estoque para O.S./pedidos em andamento.
- Alertas fora da tela (notificação do sistema / e-mail) via Function Triggers.
