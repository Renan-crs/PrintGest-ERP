## Isolamento por inquilino (multi-tenant) corrigido

### O que foi corrigido

- **Clientes da matriz sumiam**: o filtro de cadastros (`cliente`, `produto`,
  `fornecedor`, `funcionario`) só valia `filial_id` quando o usuário tinha
  filial. O usuário da **matriz** (`filial_id` NULO) ficava **sem filtro** e
  via **todas** as empresas do banco Neon compartilhado; a comparação
  `filial_id == NULL` nunca casava, então os dados da matriz vinham vazios.
  Agora a matriz/gestor enxerga **todas as filiais do seu próprio inquilino** —
  e **nunca** as de outra empresa.
- **Escopo aplicado a todo o sistema**: o mesmo critério passou a valer para
  O.S./orçamentos, vendas de balcão, dashboard, estoque/kardex, financeiro,
  fiscal, precificação, produção, projetos (Kanban), arte, agenda,
  backup, transferências e cadastros auxiliares.
- **Escrita na matriz**: registro criado pelo gestor passa a ser gravado na
  filial **MATRIZ do seu inquilino** (antes podia ficar com filial NULA —
  não pertencia a nenhuma empresa — ou cair na filial de outra empresa).
- **Transferência de estoque**: o destino precisa ser filial da **mesma
  empresa**; antes a checagem estava invertida e aceitava filial alheia.
- **Gestão de filiais** e **seletor de transferência**: passam a listar só as
  filiais do inquilino (antes listavam as de todas as empresas).
- **Bloqueio de "cliente bloqueado"** passa a valer também para o gestor da
  matriz (o `filial_id == NULL` ignorava o bloqueio em silêncio).
- **Login do gestor**: usuário com `filial_id` NULO entrou no filtro do
  inquilino pelo vínculo da filial — não havia vínculo, então não logava.
  Agora entra como gestor **apenas se o login for único** entre as empresas
  (login ambíguo é recusado, para não vazar entre inquilinos).
- **Usuário criado pela matriz** nasce na matriz do inquilino (antes ficava
  sem filial e não aparecia na gestão de usuários).
- **Gateway fiscal**: o gestor da matriz passa a enxergar a integração fiscal
  da matriz (antes procurava a filial `0`).
- **Saldo de estoque do gestor**: o saldo lido e o saldo alterado passam a ser
  o mesmo (antes a leitura vinha de uma filial e a escrita de outra — o
  kardex divergia do saldo e a segunda movimentação quebrava).
- **Registros derivados seguem o documento de origem**: versão/aprovação de
  arte, documento fiscal, consumo de produção, terceirizado, variação de
  produto, título a receber e link público nascem na filial da O.S./venda/
  produto que os originou (antes iam para a matriz e sumiam para a filial
  dona).
- **Gestor da matriz no fluxo de transferência**: conseguia registrar a saída
  mas nunca confirmar/cancelar (403). Agora o gestor opera as transferências
  do **seu** inquilino; transferências legadas entre empresas diferentes nem
  aparecem na listagem nem expõem o nome da filial alheia.
- **Login e gestão de usuários fail-closed**: com o inquilino configurado sem
  filiais, o login não busca mais usuário homônimo de outra empresa e a
  listagem de usuários devolve **apenas o gestor autenticado** em vez de
  vazar o banco inteiro.
- **Estorno de venda pelo gestor**: o cancelamento de uma venda de filial
  irmã devolvia o estoque para a **matriz** (saldo fantasma) e a filial
  vendedora ficava sem o estoque devolvido — ou o cancelamento quebrava com
  "produto sem posição de estoque". Agora o estorno volta para a **filial da
  venda**.
- **Gestão de usuários em multi-tenant**: os gestores (`filial_id` NULO) são
  contados no banco INTEIRO — com 2+ empresas, o gestor do próprio inquilino
  sumia da lista e virava 404 no PUT/DELETE/desbloquear. Agora entra o
  **gestor autenticado** (e só ele), nunca o de outra empresa.
- **Modo legado (sem CNPJ)**: o gestor voltou a gerar variações de produto e a
  usar o Kanban (o filtro comparava a filial com `[None]` e devolvia 404 em
  tudo).
- **Consumo de produção na filial da O.S.**: a previsão de insumos nascia na
  matriz (quando o gestor aprovava a O.S.) e a baixa saía na filial da O.S. —
  dois registros do mesmo documento em filiais diferentes, e a filial da O.S.
  não enxergava o consumo que ela mesma baixa. Agora ambos seguem a O.S.
- **Caixa da venda na filial da venda**: o gestor vendia na matriz e o dinheiro
  podia entrar no caixa de uma filial irmã (e o estorno voltava para o caixa
  errado). Agora o caixa é o da filial onde a venda nasce — a checagem de
  "caixa aberto" usa a mesma filial.
- **Fallback de filial global**: quando a instalação opera sem CNPJ de
  inquilino (modo legado), o sistema avisa no log se o banco tiver mais de uma
  empresa — o fallback global só é seguro em base mono-empresa.
- **Gestão de usuários pelo gestor**: o gestor cria usuário na **matriz** do
  seu inquilino, administra a própria conta (PUT/desbloquear) e desativa
  usuários das filiais do seu inquilino — sem conseguir tocar em outro
  inquilino nem se auto-desativar.

### Testes de validação

- 729 testes backend passando (24 novos em `test_escopo_tenant.py`)
- 628 testes desktop passando, 4 xfailed
- ruff limpo; auditoria automática de escopo: 0 funções com filtro cru de filial

### Nota importante (dados)

O código isola o inquilino, mas **os dados já gravados** neste banco
compartilhado ficaram presos nas filiais da empresa de demonstração. A
correção dos dados (reparenting dos clientes para a matriz da empresa
correta) é uma operação única, registrada em
`scripts/migracao_reparenting_tenant.sql`, e **precisa de backup e
confirmação** antes de ser executada.
