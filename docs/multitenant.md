# Multi-tenant no PrintGest (banco compartilhado)

O projeto Neon do PrintGest (`printg`) é **único e compartilhado entre
gráficas**. O isolamento entre elas é **lógico, por inquilino**:

## Como funciona

- **Instalador universal** (como Office/Corel): um único instalador para todas
  as gráficas. O assistente pergunta o **CNPJ da gráfica** na instalação e
  grava no `.env` da instalação (`PRINTGEST_EMPRESA_CNPJ`) — o `.env` embutido
  no pacote **não** tem CNPJ.
- **Inquilino = `empresa`** (CNPJ). O **bootstrap** (startup do Local API
  Service) garante, idempotentemente, a `empresa` + `filial` ("Matriz") +
  `admin` do inquilino.
- O **login** busca o usuário **dentro do inquilino** — o mesmo login `admin`
  pode existir em gráficas distintas, cada uma com a própria senha.
- Toda listagem/escrita é escopada por `filial_id` (`FilialDep`) → **gráfica
  A nunca vê dados da gráfica B**.

### Escopo por filial e por inquilino

O escopo tem **dois níveis** (helpers em `backend/app/services/tenants.py`):

| Situação | O que o usuário enxerga | Helper |
| --- | --- | --- |
| Usuário de **filial** (`filial_id` preenchido) | **só** a própria filial | `criterio_filial` → `coluna == filial_id` |
| **Gestor/matriz** (`filial_id` NULO) | **todas as filiais do SEU inquilino** — nunca de outra empresa | `criterio_filial` → `coluna.in_(filiais do tenant)` |
| Sem CNPJ configurado (dev/demo) | modo single-tenant legado: sem filtro | `criterio_filial` → `true()` |

- **Leitura**: todo filtro por filial passa por
  `tenants.criterio_filial(db, coluna, filial_id)` — nunca `coluna ==
  filial_id` cru (essa comparação **nunca casa com NULL** e devolvia vazio
  para a matriz).
- **Escrita**: todo registro novo passa por
  `tenants.filial_de_gravacao(db, filial_id)` — o gestor grava na **matriz do
  próprio inquilino**. Se o inquilino tem CNPJ configurado mas **não tem
  matriz**, a escrita é **recusada (409)** em vez de cair na filial de outra
  empresa.
- **Leitura + escrita na mesma linha** (saldo de estoque, consumo, venda):
  usa-se `tenants.filial_efetiva` / `filial_de_gravacao` para que o saldo
  **lido** seja exatamente o saldo **alterado** — misturar o escopo amplo
  (listagem) com a filial de gravação desvia o kardex do saldo real.
- **Registro derivado** (arte, aprovação, documento fiscal, consumo,
  terceirizado, variação, título a receber, link público) nasce na filial do
  **documento de origem** (a O.S., a venda, o produto): se nascesse na matriz
  do gestor, a filial dona da origem não enxergaria o registro.
- **Estorno/reversão** usa a filial do **documento estornado** (o estoque da
  venda volta para a filial que vendeu — não para a matriz do operador).
- **Caixa da venda**: o caixa usado é o da **filial da venda** (a matriz, para
  o gestor) e a checagem de "caixa aberto" na API usa a mesma filial — senão a
  venda nasceria na matriz com o dinheiro entrando no caixa de uma filial
  irmã.
- **Consumo de produção**: a previsão de insumos e a baixa de estoque seguem
  a **filial da O.S.** (as duas juntas) — o consumo previsto na matriz e a
  baixa na filial da O.S. deixavam o registro do mesmo documento em filiais
  diferentes.
- **Gestor sem filial** (`usuario.filial_id IS NULL`) não pertence a nenhuma
  filial: ele entra no login como gestor **apenas se o login for único**
  entre as empresas (login ambíguo é recusado — seria fuga entre inquilinos).
  Com CNPJ configurado e o inquilino **sem filiais**, o login **não** cai em
  busca global: só o gestor único entra.
- **Gestão de usuários**: o recorte usa as filiais do inquilino **mais o gestor
  autenticado** (o `filial_id` NULO não pertence a nenhuma filial — contar os
  gestores do banco inteiro faria o gestor do próprio inquilino sumir da
  lista, porque cada empresa do Neon compartilhado tem o seu).
- **Transferência entre filiais**: origem e destino precisam ser filiais da
  **mesma empresa**; o gestor registra a saída na matriz e pode confirmar /
  cancelar-transferências do seu próprio inquilino (antes recebia 403).
- O **gerente do CNPJ do inquilino** vem do `.env` da instalação
  (`PRINTGEST_EMPRESA_CNPJ`) ou do **cofre local da máquina**
  (`licenca.dat`, gravado na ativação) — nessa ordem.

> **Auditoria**: `python scripts/auditar_escopo_filial.py` lista funções de
> serviço que ainda comparam `filial_id` cru (deve retornar **0**).
> `python scripts/auditar_escopo_filial3.py` lista funções que **misturam**
> escopo amplo de leitura com filial de gravação (sinal de divergência
> read/write).

- A **licença** é por inquilino (`licenca.empresa_id`): cada instalação ativa e
  revalida a própria licença no mesmo banco.
- **Tela de ativação (Contrato B)**: pré-preenche o CNPJ instalado ("Instalado
  para: …") e o backend **recusa** ativar com CNPJ diferente do instalado
  (guard em `licensa_contrato_b.ativar`).

Sem `PRINTGEST_EMPRESA_CNPJ` (dev/demo), o sistema opera no modo single-tenant
legado: bootstrap cria a empresa demo `11111111000111`, login é global.

## Migração

`b7c8d9e0f1a2` — `licenca.empresa_id` (backfill pelo CNPJ da linha; sem
casamento, a linha fica NULL = adotável pelo inquilino que ativar) e
unicidades globais → **por filial**: `usuario.login`, `cliente.cpf_cnpj`,
`fornecedor.cpf_cnpj`, `funcionario.cpf`, `produto.codigo`.

## Provisionar uma nova gráfica (checklist)

O script `scripts/provisionar_cliente.ps1` valida (pré-voo) a gráfica no banco
compartilhado:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\provisionar_cliente.ps1 `
    -Cnpj 32667694000101 -RazaoSocial "Gráfica Exemplo Ltda"
```

Ele aponta o env de build para o CNPJ, valida com
`scripts/configurar_auth_neon.py --env-file installer/env.instalacao`
(conexão, migrations, bootstrap do inquilino e estado do admin) e devolve o env
ao estado **universal** (sem CNPJ). Com `-Empacotar`, gera o instalador
universal (`PrintGest-Setup-<versao>.exe`).

Fluxo de entrega: distribua o **mesmo instalador**; na instalação, informe o
CNPJ da gráfica; na primeira execução, a tela de ativação já vem com o CNPJ
pré-preenchido e pede o código da licença (como a chave de produto do Office).

> **Nunca** embuta CNPJ no pacote nem gere instalador por cliente — o CNPJ é
> informado na instalação. Reaproveitar env/instalador entre gráficas é
> exatamente o vazamento documentado em
> `.lgpd/incidents/2026-11-10-vazamento-entre-inquilinos.md`.

## Limites conhecidos (fase 2)

- A credencial do banco é a mesma para todos os inquilinos: o isolamento é
  aplicativo. Quem tiver o `.env` consegue conectar direto no Postgres e ver
  tudo. Evolução recomendada: **RLS por inquilino no Neon** ou um banco por
  gráfica para clientes com exigência maior de segregação (LGPD).
- **Dados gravados antes do escopo por inquilino** podem estar presos na filial
  de outra empresa (o `filial_id` apontava para a filial que existia no
  momento do cadastro). A correção é uma operação pontual de *reparenting*,
  com backup e confirmação — ver `scripts/migracao_reparenting_tenant.sql`.
