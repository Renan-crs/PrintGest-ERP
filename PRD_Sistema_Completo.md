# PrintGest ERP — Product Requirements Document (PRD) Completo

**Versão**: 1.0 — Conforme release v0.5.51
**Data**: 28 de novembro de 2026

---

## 1. Introdução

### 1.1. Visão Geral do Sistema
O PrintGest ERP é um sistema de gestão integrado para gráficas e indústrias de comunicação visual. Combina funcionalidades de cadastro de clientes e fornecedores,Orçamentos e Ordens de Serviço, Venda de Balcão (PDV), Controle de Estoque, Fiscal (IBS/CBS), Licenciamento e Configurações Administrativas.

### 1.2. Arquitetura
- **Backend**: FastAPI (Python) + SQLAlchemy + PostgreSQL (Neon/Cloud ou Embarcado)
- **Frontend Desktop**: PySide6 (Qt) com interface mockup 3.x
- **Instalação**: Único instalador que escolhe modo Servidor ou Estação via wizard
- **Multi-Tenant**: Por CNPJ/filial — cada instalação serve uma empresa (isolamento por `filial_id`)
- **Licença**: Dual AGPL-3.0 + comercial (Contrato B: CNPJ + código validado)

### 1.3. Filosofia de Design
- **Zero UAC**: Instalador não solicita elevação de privilégios; usa `%LOCALAPPDATA%\PrintGest`
- **DPAPI**: Chaves de licença e segredos protegidos pelo Crypto do Windows
- **Dados preservados**: Instalação nunca apaga dados do cliente ao reescrever
- **Branch-first no Neon**: Migrações aplicadas em branches com backup prévio
- **Single binary**: Instalador gera exe congelado com tudo incluso

---

## 2. Módulos do Sistema

### 2.1. Cadastro de Clientes (`/clientes`)
- Dados gerais (nome, documento, contato, endereço)
- Condições de pagamento (ativo: adiantado XOR sinal + percentual)
- **Novo v0.5.51**: Checkbox "Bloqueio de novos pedidos"
- Histórico de observações e fotos

### 2.2. Orçamento e Ordem de Serviço (`/os`)
- Mesma rota `/v1/os`, diferenciada por `tipo` (ORCAMENTO / OS)
- Conversão de orçamento em OS preserva histórico (`orcamento_origem_id`)
- Avanço de status por fluxo definido (`StatusOs` enum)
- Cancelamento físico (delete) ou lógico (status CANCELADO)
- Itens: produtos catálogo, avulsos, fornecedor com cotação
- Bloqueio operacional por cliente (v0.5.51)

### 2.3. Venda de Balcão / PDV (`/venda-balcao`)
- Venda rápida de serviços/impressão
- Baixa automática de estoque via `movimento_estoque`
- Kardex de saída (origem `venda_balcao`)
- Formas de pagamento (dinheiro, cartão, Pix, etc.)
- **Isenção**: Bloqueio de pedidos não se aplica

### 2.4. Configuração (`/config`)
- Dados da empresa (razao social, CNPJ, filial)
- Parâmetros de precificação (percentuais por categoria/fornecedor)
- Reajuste de preços (simular / aplicar por senha)
- **IBS/CBS (LC 214/2025)**: Tabela de alíquotas, endpoints CRUD, snapshot NF-e
- Flag `PRINTGEST_FISCAL_ENVIAR_IBS_CBS` controla envio ao gateway

### 2.5. Produtos e Estoque
- Catálogo de produtos com SKU, atributos (tamanho, marca, cor)
- Controle de estoque por filial (posição, reserva)
- Movimentação kardex (entradas/saídas com motivo/usuário)
- Lotes e variações (filhas herdam do pai)

### 2.6. Fiscal e Documentos
- Integração via gateway de terceiro (Focus NFe, PlugNotas, etc.)
- Templates genéricos para NF-e, NFC-e, NFS-e
- Consulta, emissão e cancelamento de documentos
- IBS/CBS envelope opcional (flag `fiscal_enviar_ibs_cbs`)
- Resumo fiscal por período e filial

### 2.7. Usuários e RBAC
- Perfis: `ADMIN`, `GERENTE`, `CAIXA`
- Controle de login, sessão (TTL 7 dias), bloqueio (30 min)
- Operação admin inicial (first access ou senha definida)
- Permissões por perfil definidas em `require_perfis` / `require_nivel`

### 2.8. Integrações Externas
- **RedGest**: validação de licença online (Contrato C ou B)
- **Gateway Fiscal**: terceiro emite NF-e/NFC-e/NFS-e
- **Sincronização**: outbox -> Neon em lotes com backoff
- **Cofre**: DPAPI protege credenciais de integração

### 2.9. Relatórios e Dashboard
- Visão geral de vendas, estoque, producao
- Gráficos de movimentação financeira
- Histórico de reajustes e bloqueios

---

## 3. Fluxos Principais

### 3.1. Fluxo de Cadastro de Cliente
1. Acessar cadastro de clientes (F6 ou menu)
2. Preencher dados gerais + endereço
3. Definir condições de pagamento:
   - Marcar "Pagamento adiantado (total)" OU "Sinal"
   - Informar percentual do sinal (padrão 50%)
   - **Nova opção**: Marcar "Bloqueio de novos pedidos"
4. Salvar cliente (POST /v1/clientes)
5. Cliente está pronto para uso em orçamentos, PDV, etc.

### 3.2. Fluxo de Criação de Orçamento
1. Acessar ORçamento (F2)
2. Selecionar cliente (lista ou busca)
3. Se cliente tiver `bloqueio_pedidos = true`:
   - Modal "Consultar financeiro" aparece
   - Ação bloqueada até desmarcar flag
4. Adicionar itens (produtos catálogo ou avulso)
5. Definir forma de pagamento, sinal/adiantado
6. Salvar orçamento (F10) ou converter em OS (F9)

### 3.3. Fluxo de Venda de Balcão (PDV)
1. Acessar Venda de Balcão (PDV)
2. Selecionar cliente (mesmo se `bloqueio_pedidos` estiver marcado)
3. Adicionar itens (produtos de estoque ou avulso)
4. Fechar caixa (formas de pagamento)
5. Sistema baixa estoque e registra kardex automaticamente
6. Bloqueio **não interfere** — venda segue normalmente

### 3.4. Fluxo de Reajuste de Preços
1. Acessar Configuração → Parâmetros de Precificação
2. Definir percentuais por categoria ou fornecedor
3. Simular reajuste (preview dos efeitos)
4. Aplicar (requer senha de admin)
5. Histórico gravado em `preco_reajuste_historico`
6. Todos os produtos da categoria/fornecedor atualizam seus preços de venda

### 3.5. Fluxo de IBS/CBS (LC 214/2025)
1. Cadastrar alíquotas no módulo Config → IBS/CBS
2. Contador fornece as alíquotas corretas
3. As alíquotas ficam armazenadas na tabela `ibs_cbs_aliquota`
4. Flag `PRINTGEST_FISCAL_ENVIAR_IBS_CBS = false` por padrão
5. Ao emitir documento fiscal com flag ligada, bloco `ibs_cbs` entra no payload
6. Enviado ao gateway de terceiro (não pelo PrintGest diretamente)

---

## 4. Modelos de Dados Principais

### 4.1. Cliente (`app/models/cadastros.py`)
Tabela `cliente` com os campos mais relevantes:

| Campo | Tipo | Descrição |
|---|---|---|
| `id` | BIGINT | PK |
| `filial_id` | BIGINT | FK → filial (multi-tenant) |
| `nome_razao` | VARCHAR(200) | Nome ou razão social (não nulo) |
| `tipo_pessoa` | ENUM(PF/PJ) | Pessoa Física ou Jurídica |
| `cpf_cnpj` | VARCHAR(18) | Documento (único por filial) |
| `pagamento_adiantado` | BOOLEAN | 100% total na abertura |
| `sinal` | BOOLEAN | Vende com sinal percentual |
| `sinal_pct` | NUMERIC(5,2) | Percentual do sinal (0-100, default 50) |
| `bloqueio_pedidos` | BOOLEAN | **v0.5.51**: Bloqueia OS/orçamento (default false) |
| `ativo` | BOOLEAN | Ativo/inativo (default true) |
| `created_at` | TIMESTAMP | Criação automática |

**Constraints**:
- `ck_cliente_adiantamento_exclusivo`: NOT (pagamento_adiantado AND sinal)
- `ck_cliente_sinal_pct`: sinal_pct BETWEEN 0 AND 100
- `uq_cliente_filial_cpf_cnpj`: UNIQUE(filial_id, cpf_cnpj)

### 4.2. Ordem de Serviço (`app/models/movimento.py`)
Tabela `ordem_servico` com:

| Campo | Tipo | Descrição |
|---|---|---|
| `id` | BIGINT | PK |
| `filial_id` | BIGINT | FK → filial |
| `tipo` | ENUM(ORCAMENTO/OS) | Distingue orçamento de OS |
| `status` | ENUM(ABERTO/PRODUCAO/ENTREGUE/CANCELADO) | Fluxo de status |
| `cliente_id` | BIGINT | FK → cliente (nullable para avulso) |
| `cliente_nome_avulso` | VARCHAR | Nome sem cadastro |
| `valor_itens` | NUMERIC | Soma dos itens |
| `valor_total` | NUMERIC | Total com desconto |
| `valor_sinal` | NUMERIC | Valor do sinal (se houver) |
| `forma_pagamento` | ENUM | Dinheiro, cartão, Pix, etc. |
| `orcamento_origem_id` | BIGINT | Para conversão OS ← orçamento |
| `vendedor_id`, `atendente_id` | BIGINT | Usuários responsáveis |
| `desconto` | NUMERIC | Desconto aplicado |
| `data_previsao_entrega` | DATE | Data prevista |
| `observacoes` | TEXT | Observações livres |

### 4.3. IBS/CBS Aliquota (`app/models/fiscal.py`)
Tabela `ibs_cbs_aliquota` (migração v0.5.43):

| Campo | Tipo | Descrição |
|---|---|---|
| `id` | BIGINT | PK |
| `filial_id` | BIGINT | FK → filial |
| `aliquota_ibs` | NUMERIC | Alíquota IBS (%) |
| `aliquota_cbs` | NUMERIC | Alíquota CBS (%) |
| `data_vigencia_inicio` | DATE | Data de início da vigência |
| `data_vigencia_fim` | DATE | Data de fim da vigência (nullable) |
| `descricao` | VARCHAR | Descrição da regra |
| `ativo` | BOOLEAN | Ativa/inativa |

**Endpoints CRUD**: `/v1/config/ibs-cbs-aliquotas`

### 4.4. Licença (`app/models/licenca.py`)
Contrato B (padrão atual): validação por CNPJ + código de ativação.

- Chave armazenada encriptada via DPAPI em `%LOCALAPPDATA%\PrintGest\licenca.dat`
- Refresh a cada 6h (consulta RedGest)
- Tolerância de 72h após `expira_em`
- Backoff exponencial: 60/300/900/3600s com jitter 20%

---

## 5. API REST — Endpoints Principais

### 5.1. Clientes
| Método | Endpoint | Descrição |
|---|---|---|
| `GET /v1/clientes` | Listar clientes da filial |
| `POST /v1/clientes` | Criar novo cliente |
| `GET /v1/clientes/{id}` | Consultar cliente |
| `PUT /v1/clientes/{id}` | Atualizar cliente (inclui `bloqueio_pedidos`) |

### 5.2. Ordens de Serviço
| Método | Endpoint | Descrição |
|---|---|---|
| `POST /v1/os` | Criar OS/orçamento |
| `GET /v1/os` | Listar OS/orçamentos com paginação |
| `GET /v1/os/{id}` | Consultar OS/orçamento específico |
| `PATCH /v1/os/{id}/status` | Avançar status |
| `POST /v1/os/{id}/converter` | Converter orçamento em OS |

### 5.3. Venda de Balcão
| Método | Endpoint | Descrição |
|---|---|---|
| `POST /v1/vendas` | Criar venda de balcão |
| `GET /v1/vendas` | Listar vendas |

### 5.4. Configuração / Fiscal
| Método | Endpoint | Descrição |
|---|---|---|
| `GET /v1/config/empresa` | Dados da empresa |
| `PUT /v1/config/empresa` | Atualizar dados da empresa |
| `GET /v1/config/ibs-cbs-aliquotas` | Listar alíquotas |
| `POST /v1/config/ibs-cbs-aliquotas` | Criar nova alíquota |
| `PUT /v1/config/ibs-cbs-aliquotas/{id}/encerrar` | Encerrar alíquota |
| `GET /v1/fiscal/resumo` | Resumo fiscal por filial |

### 5.5. Usuários
| Método | Endpoint | Descrição |
|---|---|---|
| `POST /v1/auth/login` | Autenticação |
| `POST /v1/auth/logout` | Encerrar sessão |
| `GET /v1/usuarios` | Listar usuários (admin) |

---

## 6. Segurança e Conformidade

### 6.1. Multi-Tenant Isolamento
- Todos os dados são filtrados por `filial_id`
- Nenhum cliente/fornecedor/funcionário cruza fronteiras de empresa
- A flag `bloqueio_pedidos` é filtrada pelo mesmo mecanismo

### 6.2. Proteção de Dados (Windows)
- Chaves de licença: DPAPI, escopo de máquina (`%LOCALAPPDATA%\PrintGest`)
- Credenciais de integração: arquivo cifrado no mesmo cofre
- Dados de cliente: banco de dados PostgreSQL (Neon ou Embedded)

### 6.3. Logs de Segurança
- `log_seguranca.py` registra: login, logout, mudanças de perfil, alterações administrativas
- Retenção configurável; em produção logs vão ao arquivo (uvicorn)
- Mascaramento de segredos em todos os logs (`mascarar()` utility)

### 6.4. Conformidade Fiscal
- PrintGest **não emite** NF-e/NFC-e/NFS-e diretamente
- Usa gateway de terceiros (Focus NFe, PlugNotas, eNotas, API prefeitura)
- Integração via variáveis de ambiente (nunca no código fonte)
- Dados fiscais armazenados em `documento_fiscal` com snapshot `ibs_cbs`

### 6.5. Licença Dual
- **AGPL-3.0**: Código fonte aberto; direitos de usar, modificar, distribuir
- **Comercial**: Licença proprietária para uso em projeto gráfico comercial
- Handshake por CNPJ + código (Contrato B) ou validação online (Contrato C)

---

## 7. Infraestrutura e Deploy

### 7.1. Instalador Único
- **Modo Servidor**: Instala API + banco local + compute Neon branch
- **Modo Estação**: Conecta em servidor existente, informa endpoint
- **Wizard**: Primeira tela do instalador escolhe modo
- **Zero UAC**: Não pede elevação; usa `%LOCALAPPDATA%`
- **Preservação de dados**: Instalação nova não apaga dados existentes

### 7.2. Requisitos de Hardware
- **Minimo**: 2GB RAM, 2GHz CPU, 500MB disco
- **Recomendado**: 4GB RAM, 4CPU, 1GB disco + backup regular
- **PostgreSQL**: Versão 15+ (Neon managed ou Embedded)

### 7.3. Dependências de Sistema
- Windows 10/11 (principal); Linux (servidor) possível via Wine/Container
- .NET Runtime (para alguns helpers do instalador)
- Visual C++ Redistributable (já incluso no exe)

### 7.4. Ambientes
- **Dev**: Banco local Embedded, defaults seguros
- **Local**: API em localhost, conecta ao próprio banco
- **Teste**: Suite pytest com banco efêmero
- **Produção**: Neon branch dedicada, API com hostname próprio

---

## 8. Testes e Qualidade

### 8.1. Suite de Testes
- **Backend**: 543+ testes (pytest, cobertura alta)
- **Desktop**: 585+ testes (PySide6 + mock HTTP)
- **Fumaça**: Scripts `scripts_fumaca.py` validam rotas críticas
- **Mutação**: 84/84 mutants mortos (zero sobreviventes) — cobertura validada

### 8.2. Qualidade de Código
- ** Ruff** (linting) — configurado em `pyproject.toml`
- **Mypy** (type checking) — typeshed compatível
- **Pytest** — fixtures em `tests/conftest.py`
- **Git hooks** (pre-commit) — se houver configuração

### 8.3. Testes de Instalador
- `scripts/empacotar.ps1` — gera exe + latest.json
- `scripts/testes_mutabilidade.py` — verifica mutants
- `scripts/validar_regra_instalador.ps1` — valida regras de instalação

---

## 9. Roadmap e Próximos Passos

### 9.1. Itens Concluídos (v0.5.x)
- v0.5.48: Orçamento sem sobreposição, rastreabilidade de pagamento
- v0.5.49: IBS/CBS envelope fix, integrações fix, alinhamento de formulários
- v0.5.50: Layout do PDV, campos sem sobreposição
- v0.5.51: **Bloqueio de novos pedidos por cliente** (novo)

### 9.2. Planejado Próximos
- Decisão sobre escopo de `bloqueio_pedidos` (PDV vs orçamento/O.S. — já definido em v0.5.51)
- Modelo de licença 5/100 máquinas por chave (estudo de migração Contrato C)
- Watchdog/serviço Windows (recusado — quebra zero-UAC/DPAPI)
- Aprofundamento IBS/CBS: validação automática com contador

### 9.3. Longo Prazo
- Aplicativo mobile (cliente leitura de ordens)
- Integração com WhatsApp Business para comunicação com clientes
- Dashboard avançado com PowerBI/Metabase conexão
- API pública para parceiros e integrações customizadas

---

## 10. Glossário

| Termo | Significado |
|---|---|
| **Filial** | Instância de dados por empresa (CNPJ). Um banco Neon pode ter várias filiais. |
| **Inquilino** | Sinônimo de filial no contexto multi-tenant. |
| **OS** | Ordem de Serviço; registro de trabalho a ser executado. |
| **Orçamento** | Registro preliminar que pode ser convertido em OS. |
| **PDV** | Point of Sale — Venda de balcão, serviços rápidos como impressão. |
| **IBS** | Imposto sobre Bens e Serviços — nova regra da Reforma Tributária (LC 214/2025). |
| **CBS** | Contribuição sobre Bens e Serviços — complemento do IBS. |
| **Contrato B** | Modelo de licença: validação por CNPJ + código ativo localmente. |
| **Contrato C** | Modelo de licença: validação online via API RedGest/keyserver. |
| **DPAPI** | Data Protection API do Windows; criptografia de chave por usuário/máquina. |
| **Mutante** | Em testes de mutação: código artificialmente quebrado para validar testes. |
| **Watchdog** | Serviço Windows de monitoramento (não implementado por compromisso zero-UAC). |

---

## 11. Contatos e Suporte

- **GitHub Issues**: https://github.com/Renan-crs/PrintGest-ERP/issues
- **Release Notes**: https://github.com/Renan-crs/PrintGest-ERP/releases
- **Documentação Adicional**: `docs/` pasta do repositório
- **Email de Suporte**: (não definido — consultar admin do projeto)

---
**Documento gerado automaticamente em 28/11/2026**
**Versão correlata: v0.5.51 - Bloqueio de novos pedidos**