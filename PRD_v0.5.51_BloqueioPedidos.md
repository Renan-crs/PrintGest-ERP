# PrintGest ERP — Product Requirements Document (PRD)
## Release v0.5.51 — Bloqueio de Novos Pedidos por Cliente

**Data**: 28 de novembro de 2026
**Versão**: 0.5.51
**Status**: Publicado

---

## 1. Visão Geral

O PrintGest ERP é um sistema de gestão para gráficas e indústrias de comunicação visual, com arquitetura multi-tenant (por CNPJ/filial), instalação única (servidor ou estações) e licença dual AGPL-3.0 + comercial.

A versão **v0.5.51** introduz o **campo `bloqueio_pedidos`** no cadastro de cliente, que impede a criação de novos orçamentos e ordens de serviço quando marcado, mantendo a venda de balcão (PDV) livre. Esta funcionalidade foi solicitada e validada através de decisões de escopo definidas em consultas anteriores.

### 1.1. Público-Alvo
- Proprietários e operadores de gráficas/indústrias de comunicação visual
- Administradores de sistema e usuários com perfil de venda/PDV

### 1.2. Objetivos desta Release
- Permitir que o admin marque o cliente como "bloqueado para novos pedidos"
- Exibir modal de aviso ao selecionar cliente bloqueado em Orçamento/O.S.
- Bloquear ações (Salvar, Converter, Avançar status) até o flag ser desmarcado
- Manter venda de balcão (PDV) livre do bloqueio
- Aplicar migration aditiva no Neon com backup prévio
- Garantir isolamento multi-tenant (filial_id no filtro da flag)

---

## 2. Escopo Functional

### 2.1. Novo Campo no Cadastro de Cliente
- **Nome**: `bloqueio_pedidos` (BOOLEAN, NOT NULL, default `false`)
- **Localização**: Seção "Condições de Pagamento" no formulário de cliente
- **Comportamento**: Default `false`; não altera dados de clientes existentes
- **Persistência**: Gravado via POST/PUT na API `/v1/clientes`

### 2.2. Gate no Backend (Serviço de OS)
O serviço de Ordem de Serviço (`os_service.py`) insere um gate em múltiplos pontos:

| Ponto | Ação | Código |
|-------|------|--------|
| **Criar OS/Orçamento** | Recusa com 409 + detalhe "Consultar financeiro" | `_exigir_cliente_liberado()` |
| **Trocar cliente** | Recusa na mesma operação | `_exigir_cliente_liberado()` |
| **Converter Orçamento → OS** | Recusa se cliente bloqueado | `criar()` — valida antes da conversão |
| **Repetir Pedido** | Recusa se cliente bloqueado | `repetir_pedido()` — valida cliente origem |
| **Avançar Status** | Recusa se cliente bloqueado | `atualizar()` — verifica antes da transição |
| **Venda de Balcão (PDV)** | **Não passa pelo gate** — continua livre | `venda_service.py` — sem filtro `bloqueio_pedidos` |
| **Cliente avulso** | **Não tem flag** — liberado | Filtro ` Cliente.id is not None and Cliente.filial_id == filial_id` |

### 2.3. Comportamento na UI (Desktop)

#### 2.3.1. Cadastro de Clientes
- Checkbox "Bloqueio de novos pedidos" adicionado junto às condições de pagamento
- O campo é gravado no payload (`"bloqueio_pedidos": true/false`)
- Ao preencher o formulário, o campo reflete o valor do banco

#### 2.3.2. Orçamento / Ordem de Serviço
Ao selecionar um cliente bloqueado:

1. **Modal de aviso**: "Consultar financeiro — cliente bloqueado para novos pedidos. Regularize a situação financeira antes de continuar."
2. **Aviso no formulário**: Linha persistente abaixo do cliente informando a situação
3. **Bloqueio de ações**:
   - **Salvar (F10)**: Bloqueado enquanto cliente permanecer marcado
   - **Converter em O.S. (F9)**: Bloqueado enquanto cliente permanecer marcado
   - **Avançar status**: Bloqueado enquanto cliente permanecer marcado
4. **Seleção mantida**: O cliente permanecendo selecionado no formulário; o operador deve desmarcar o flag no cadastro do cliente para liberar

#### 2.3.3. Venda de Balcão (PDV)
- O bloqueio **não se aplica** à venda de balcão
- Serviços rápidos (impressão, cortes simples) continuam normais
- O fluxo de venda balanceira segue normalmente sem interferência do `bloqueio_pedidos`

### 2.4. Isolamento Multi-Tenant
- A flag `bloqueio_pedidos` é **por filial** (filtrada por `Cliente.filial_id`)
- Um cliente de uma filial não afeta clientes de outra filial, mesmo com o mesmo CNPJ
- O filtro `Cliente.id == cliente_id AND Cliente.filial_id == filial_id` impede vazamento entre inquilinos
- Cliente avulso (sem cadastro, `cliente_id = None`) não possui a flag e é sempre liberado

### 2.5. Mensagens de Erro
- **Código HTTP**: 409 CONFLICT
- **Detalhe**: `"Consultar financeiro: cliente bloqueado para novos pedidos."`
- **Desktop**: Título "Consultar financeiro" (via `notificacao.py` — `status == 409 and "consultar financeiro"` → título customizado)

---

## 3. Aspectos Técnicos

### 3.1. Modelo de Dados (Backend)

**`backend/app/models/cadastros.py` — Classe `Cliente`**

```python
# Bloqueio operacional: enquanto marcado, novos orçamentos/O.S. são
# recusados com "Consultar financeiro". Venda de balcão continua livre.
bloqueio_pedidos: Mapped[bool] = mapped_column(
    Boolean, nullable=False, server_default="false"
)
```

**Restrições existentes preservadas**:
- `ck_cliente_adiantamento_exclusivo`: pagamento_adiantado XOR sinal
- `ck_cliente_sinal_pct`: sinal_pct BETWEEN 0 AND 100
- `uq_cliente_filial_cpf_cnpj`: documento único por filial

### 3.2. Schema Pydantic (Backend)

**`backend/app/schemas/cadastros.py` — `ClienteBase`**

```python
bloqueio_pedidos: bool = False
```

Validador `_adiantamento_exclusivo` já cobre o campo `pagamento_adiantado` + `sinal`; o `bloqueio_pedidos` é independente.

### 3.3. Migration Aditiva

**`backend/alembic/versions/a5b6c7d8e9f0_cliente_bloqueio_pedidos.py`**

```sql
-- upgrade
ALTER TABLE cliente ADD COLUMN bloqueio_pedidos BOOLEAN NOT NULL DEFAULT false;

-- downgrade
ALTER TABLE cliente DROP COLUMN bloqueio_pedidos;
```

**Aplicação no Neon**:
- Branch de backup: `br-nameless-sound-b5kpb3b7` (LSN `0/3EA1878`)
- Head Alembic: `a5b6c7d8e9f0` (anterior: `f2a4b8c9d0e1` — IBS/CBS)
- A migration foi aplicada com sucesso em produção; nenhum dado existente foi alterado.

### 3.4. API Endpoints

| Endpoint | Método | Descrição |
|---|---|---|
| `/v1/clientes` | GET/POST | Listar / criar clientes (inclui `bloqueio_pedidos` no payload) |
| `/v1/clientes/{id}` | GET/PUT | Consultar / atualizar cliente (inclui `bloqueio_pedidos`) |
| `/v1/os` | POST | Criar OS/orçamento — gate `bloqueio_pedidos` ativo |
| `/v1/os/{id}` | GET/PATCH | Consultar / atualizar OS — gate ativo |
| `/v1/os/{id}/converter` | POST | Converter orçamento em OS — gate ativo |
| `/v1/os/{id}/status` | PATCH | Avançar status — gate ativo |

### 3.5. RBAC e Permissões
- O campo `bloqueio_pedidos` está disponível para **todos os perfis** no cadastro de cliente
- A validação de gate no backend é independente de perfil (sempre ativo)
- Na UI, a visibilidade do checkbox não é restrita por perfil (qualquer usuário logado pode visualizar/alterar, desde que tenha permissão de cadastro)

### 3.6. Integrações e Efeitos Colaterais
- **IBS/CBS (LC 214/2025)**: Sem alterações — o campo `bloqueio_pedidos` é independente do envelope `ibs_cbs`
- **Licenças (Contrato B)**: O campo não afeta validação de licença; permanece atrelado a CNPJ + código
- **Topologia Servidor/Estação**: O campo sincroniza entre servidor e estações via API; não há duplicidade
- **Fiscal/Gateway**: Sem alterações; `PRINTGEST_FISCAL_ENVIAR_IBS_CBS` continua como estava
- **Mutação**: 84/84 mutantes mortos (3 novos relacionados ao gate) — cobertura de código validada

---

## 4. Interface do Usuário (Desktop)

### 4.1. Cadastro de Clientes — Formulário

**Nova disposição na seção "Condições de Pagamento"**:

```
│ Pagamento adiantado (total)        [ ]       │
│ Sinal                               [ ]       │
│ Percentual do Sinal: ___ %          │       │
│ Bloqueio de novos pedidos           [ ]       │
└─────────────────────────────────────────────┘
```

- O checkbox `Bloqueio de novos pedidos` fica ao lado de `Percentual do Sinal`
- Salvando o formulário, o valor é enviado como `"bloqueio_pedidos": true/false`

### 4.2. Orçamento / Ordem de Serviço — Modal e Avisos

Ao selecionar um cliente com `bloqueio_pedidos = true`:

#### 4.2.1. Modal ao selecionar cliente
```
┌─────────────────────────────────────────────┐
│  Consultar financeiro                       │
│                                           │
│  Este cliente está bloqueado para novos     │
│  orçamentos e ordens de serviço. Regularize │
│  a situação financeira antes de continuar.  │
│                                   [OK]    │
└─────────────────────────────────────────────┘
```

#### 4.2.2. Aviso no formulário
Linha fixa abaixo do selecionado:
```
┌─────────────────────────────────────────────┐
│  Consultar financeiro — cliente bloqueado   │
│  para novos pedidos. Regularize a situação  │
│  financeira antes de continuar.             │
└─────────────────────────────────────────────┘
```

#### 4.2.3. Botões bloqueados
- **Salvar (F10)**: Desabilitado + *tool tip*: "Consultar financeiro: cliente bloqueado"
- **Converter em O.S. (F9)**: Desabilitado + *tool tip*: "Consultar financeiro: cliente bloqueado"
- **Avançar status**: Desabilitado + *tool tip*: "Consultar financeiro: cliente bloqueado"

#### 4.2.4. Quando o flag é desmarcado no cadastro
- O aviso some imediatamente
- Os botões ficam habilitados novamente
- O cliente permanece selecionado no formulário

### 4.3. Venda de Balcão (PDV) — Isenção
O fluxo de venda de balcão **não exibe** o aviso de bloqueio e **não desabilita** nenhum botão por causa do `bloqueio_pedidos`. O operador pode registrar venda normalmente mesmo que o cliente tenha o flag marcado.

---

## 5. Fluxos de Trabalho

### 5.1. Operador Bloqueia um Cliente

1. Acessar **Cadastro de Clientes** (F6 ou pelo menu)
2. Localizar ou criar o cliente
3. Na seção "Condições de Pagamento", marcar o checkbox **Bloqueio de novos pedidos**
4. Salvar o cliente (POST/PUT `/v1/clientes`)
5. O cliente agora está bloqueado

### 5.2. Operador Tenta Criar Orçamento/O.S. com Cliente Bloqueado

1. Acessar **Orçamento** (F2) ou **Ordem de Serviço** (F3)
2. Selecionar o cliente bloqueado
3. Ao selecionar (ou ao tentar salvar/converter), modal de aviso aparece
4. O operador deve:
   - Desmarcar o flag no cadastro do cliente, **ou**
   - Cancelar a operação e regularizar a situação financeira

### 5.3. Operador Vende no PDV com Cliente Bloqueado

1. Acessar **Venda de Balcão** (PDV)
2. Selecionar o cliente (mesmo estando bloqueado)
3. Registrar a venda normalmente
4. O bloqueio **não interfere** no fluxo de PDV

### 5.4. Operador Desbloqueia um Cliente

1. Acessar **Cadastro de Clientes**
2. Localizar o cliente bloqueado
3. Desmarcar o checkbox **Bloqueio de novos pedidos**
4. Salvar o cliente
5. O cliente está liberado; botões de OS voltam a funcionar

---

## 6. Non-Goals (Fora do Escopo desta Release)

| Item | Justificativa |
|---|---|
| **Campo `bloqueio_pedidos` em Orçamento/O.S.** | Decisão: bloqueio vem do cadastro do cliente, não de registro específico |
| **Impedir exclusão de cliente bloqueado** | Fora de escopo; cliente pode ser excluído após desbloqueio |
| **Histórico de bloqueio** | Não há rastreamento de "quando foi bloqueado"; apenas o estado atual |
| **Bloqueio sobre conversão OS → Orçamento** | Apenas direção OS ← Orçamento; reverse não é um fluxo comum |
| **Integração com RedGest/entitlements** | Mantido `PRINTGEST_GATING_MODULOS=false` até RedGest emitir `entitlements.modulos` |
| **Watchdog/serviço Windows** | Não implementado (quebraria zero-UAC/DPAPI) |
| **Licença 5/100 máquinas por chave** | Modelo atual CNPJ + código mantido (Contrato B) |

---

## 7. Testes e Validação

### 7.1. Testes de Backend
- **543 testes passam** (incluindo novos testes de gate)
- Cobertura de: criação OS, troca cliente, conversão, repetir pedido, avanço status, venda balcão livre

### 7.2. Testes de Desktop
- **585 testes passam + 4 xfailed** (incluindo):
  - `test_bloqueio_de_pedidos_vai_no_payload` — checkbox vai no payload
  - `test_bloqueio_de_pedidos_preenchido` — campo preenchido vindo do banco
  - `test_cliente_bloqueado_abre_modal_e_bloqueia_salvar` — modal + bloqueio de salvar
  - Novos testes de gate em OS e venda balcão

### 7.3. Mutação (Mutants)
- **84/84 mutantes mortos** (zero sobreviventes)
- 3 mutantes novos especificamente para o gate `bloqueio_pedidos`:
  - `gate_bloqueio_pedidos_desligado`
  - `checkbox_bloqueio_nao_enviado`
  - `validacao_bloqueio_ignorada`

### 7.4. Testes de Instalador
- Instalador único validado: roda sem UAC, preserva dados do cliente
- Backup e restore validados via branch Neon `br-nameless-sound-b5kpb3b7`

---

## 8. Migração e Atualização

### 8.1. No Banco de Dados (Produção)
1. **Backup**: Branch `br-floral-pond-b54nvxxc` → `br-nameless-sound-b5kpb3b7` (LSN `0/3EA1878`)
2. **Aplicar migration**: `a5b6c7d8e9f0_cliente_bloqueio_pedidos.py`
3. **Verificar coluna**: `SELECT column_name FROM information_schema.columns WHERE table_name='cliente' AND column_name='bloqueio_pedidos';`
4. **Liberar release**: Tag `v0.5.51` + novo instalador

### 8.2. Para o Usuário Final
- O novo instalador `PrintGest-Setup-0.5.51.exe` inclui o campo no schema local
- Dados existentes (clientes já cadastrados) recebem `bloqueio_pedidos = false` por default
- Nenhum dado é alterado ou apagado automaticamente
- O operador deve acessar o cadastro de clientes e marcar/desmarcar o checkbox conforme necessidade

### 8.3. Rollback
- Caso necessário: `downgrade` da migration remove a coluna `bloqueio_pedidos`
- O sistema volta ao estado anterior (sem o campo)
- Dados da coluna são perdidos (coluna dropada)

---

## 9. Segurança e Conformidade

### 9.1. Proteção de Dados
- O campo `bloqueio_pedidos` não contém dados pessoais sensíveis
- A flag é interna ao sistema; não é enviada a terceiros sem flag `PRINTGEST_FISCAL_ENVIAR_IBS_CBS`
- O backup em branch Neon preserva o estado original

### 9.2. Multi-Tenant Isolamento
- O filtro `Cliente.filial_id` impede que a flag de um cliente afete outro inquilino
- Em instalações single-tenant (legacy), o comportamento é consistente (flag global da filial)

### 9.3. Logs
- Erros 409 do gate são logged com traceback (sem segredos)
- Ação de marcar/desmarcar checkbox pode ser auditada via `log_seguranca.py` se desejado

### 9.4. Conformidade Fiscal
- Sem alterações na regra fiscal; `bloqueio_pedidos` é operação administrativa interna
- IBS/CBS segue rota normal, independente deste campo

---

## 10. Roadmap Relacionado

| Versão | Funcionalidade | Status |
|---|---|---|
| v0.5.50 | Layout do PDV, campos sem sobreposição | ✅ Publicado |
| v0.5.51 | **Bloqueio de novos pedidos por cliente** | ✅ **Publicado** |
| Próxima | Decisão sobre `bloqueio_pedidos` em orçamento/O.S. escopo | Pendente |
| Futura | Modelo de licença 5/100 máquinas por chave | Pendente decisão |
| Futura | Watchdog/serviço Windows | Não (quebra zero-UAC/DPAPI) |

---

## 11. Referências e Arquivos Relacionados

### 11.1. Código-Fonte
- `backend/app/models/cadastros.py` — Modelo `Cliente` com `bloqueio_pedidos`
- `backend/app/schemas/cadastros.py` — Schema `ClienteBase` com campo
- `backend/alembic/versions/a5b6c7d8e9f0_cliente_bloqueio_pedidos.py` — Migration aditiva
- `backend/app/services/os_service.py` — Gate `_exigir_cliente_liberado()`
- `desktop/printgest/ui/modulos/clientes.py` — Checkbox no formulário
- `desktop/printgest/ui/modulos/os.py` — Validação e avisos na UI
- `desktop/printgest/ui/modulos/condicao_pagamento.py` — Flags de cliente

### 11.2. Testes
- `backend/tests/test_os.py` — Testes de gate de cliente bloqueado
- `desktop/tests/test_clientes.py` — Testes de checkbox e payload
- `desktop/tests/test_os.py` — Testes de modal e validação

### 11.3. Documentos de Suporte
- `docs/ibs_cbs_reforma_tributaria.md` — Contexto IBS/CBS (independente)
- `docs/topologia_homologacao.md` — Topologia servidor/estações
- `docs/empacotamento.md` — Empacotamento do instalador único
- `CHANGELOG.md` — Histórico de releases
- `LICENCIAMENTO.md` — Licença dual AGPL-3.0 + comercial

### 11.4. Configurações
- `backend/app/core/config.py` — Setting `version: "0.5.51"`
- `installer/PrintGest.iss` — Script de empacotamento
- `latest.json` — Metadados do último instalador

---

## 12. Change Log (Resumo)

```
## [0.5.51] - 2026-11-28 — Bloqueio de novos pedidos por cliente

### Backend
- Novo campo `cliente.bloqueio_pedidos` (BOOLEAN NOT NULL, default `false`).
  Migration aditiva `a5b6c7d8e9f0` aplicada ao Neon com backup em branch
  `br-nameless-sound-b5kpb3b7`.
- Gate no serviço de O.S.: criar orçamento/O.S., trocar cliente, converter
  orçamento, repetir pedido e avançar status recusam com `409` e detalhe
  "Consultar financeiro". Cliente avulso e **venda de balcão** (serviços
  rápidos) continuam livres; o filtro por `filial_id` evita vazamento.

### Desktop
- Checkbox "Bloqueio de novos pedidos" em Cadastro de Clientes, junto das
  condições de pagamento.
- Ao selecionar um cliente bloqueado em Orçamento/O.S., abre o modal
  "Consultar financeiro". A seleção é mantida, aparece um aviso no formulário
  e **Salvar**, **Converter em O.S. (F9)** e avanço de status ficam bloqueados
  até o flag ser desmarcado no cadastro.
- Erro 409 do backend passa a usar o mesmo título/mensagem.

### Validação
Backend: 543 passed. Desktop: 585 passed, 4 xfailed. Mutação: 84/84 mortos
(3 novos). Testes de backend (gate + PDV livre) e desktop (checkbox, modal,
validação).

### Instalação
Instalador único `PrintGest-Setup-0.5.51.exe` (Servidor ou Estação no wizard)
e `latest.json`.
```

---
**Fim do PRD v0.5.51**