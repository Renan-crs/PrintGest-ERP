# Changelog

Histórico de versões do **PrintGest ERP**. Formato inspirado em
[Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e versionamento
semântico.

As versões correspondem a tags anotadas neste repositório; o commit de destino
de cada tag está indicado para rastreabilidade.

---

## [0.6.48] - 2027-01-01 — Sync espera a internet voltar (sem DLQ em queda)

### Corrigido

- **Queda de internet não manda evento para a DLQ**: falha de conexão/DNS/
  timeout ao consolidado não consome tentativa do evento; ele permanece
  pendente, com próxima verificação espaçada, e drena sozinho em ordem
  quando a rede volta. Antes, ~2 h de queda esgotavam o backoff e geravam
  DLQ em massa com reprocesso manual. Erro retornado pelo servidor segue
  a classificação permanente/transitório do AUD-05 (evento venenoso
  continua indo para a DLQ). O diagnóstico passa a mostrar quantos
  eventos estão só aguardando conexão.

---

## [0.6.47] - 2027-01-01 — Caminho de instalação customizado (fora do C:)

### Adicionado

- **Instalação nova pode escolher a pasta** (Servidor e Estação): a página
  de destino aparece só na instalação nova, com padrão
  `C:\Program Files\PrintGest` e outro disco local fixo aceito (ex.:
  `D:\PrintGest`, inclusive com espaços/acentos) — útil quando o disco do
  sistema é pequeno e o banco/backups devem ficar no disco de dados.
  Destino validado no wizard e no silencioso: disco local fixo (rede/UNC,
  removível e letra mapeada são recusados — a tarefa SYSTEM sobe no boot e
  o PostgreSQL embarcado exige disco local), espaço livre mínimo (4 GB no
  Servidor novo, 1 GB na Estação/atualização), sem raiz de disco, pasta do
  Windows ou perfil do usuário, com mensagem clara ao operador.
- **Atualização nunca muda de pasta**: o instalador lê o `InstallLocation`
  registrado e mira a instalação existente (página de destino pulada), o
  atualizador silencioso passa `/DIR=` com a pasta atual e destino
  divergente **aborta com orientação** em vez de criar uma segunda
  instalação vazia e orfanar os dados — o risco que impedia liberar a
  página de destino. Mudar de disco continua sendo backup → desinstalar
  (dados preservados) → instalar no destino → restaurar; migração
  assistida de instalação existente não faz parte desta versão.
- **ACL da raiz fora de Program Files**: binários somente leitura para
  usuários comuns (SYSTEM/Administradores/instalador com controle total,
  Usuários leitura/execução herdado), mantendo `users-modify` só nos
  diretórios de dados e as restrições de postgres/tls/.env. Sem isso, num
  disco de dados típico um usuário comum poderia trocar o executável que a
  tarefa roda como SYSTEM no boot. Em Program Files nada muda.
- Validador do instalador e teste estático espelho ganham as regras novas
  (destino, detecção, validação, ACL e `/DIR=` no atualizador).

---

## [0.6.46] - 2027-01-01 — Inicialização duplicada no Windows corrigida

### Corrigido

- **Desktop abria duas vezes no logon**: o instalador gravava o autostart
  com `Root: HKA` achando que era o usuário que instalou, mas em modo
  administrativo HKA é **HKLM**; somado à entrada **HKCU** que o app grava,
  o Windows executava as duas. Agora o dono único é o app em HKCU (padrão
  ligado, desligável em Personalização — desligar passa a desligar de
  verdade), o instalador não grava autostart e a atualização apaga o valor
  legado em `HKLM\...\Run` (inclusive visão WOW6432Node), limpando
  instalações já duplicadas. A desinstalação remove HKLM legado e a HKCU do
  usuário que desinstala. Usuário secundário que herdava o autostart pela
  máquina só passa a receber depois de abrir o app uma vez.
- **Instância única do desktop** por sessão do Windows (mutex
  `Local\PrintGestERP-Desktop`, só no pacote): segunda abertura foca a
  janela existente e sai, sem tocar no registro nem no daemon. Outro
  usuário logado na mesma máquina não é bloqueado.
- **Daemon com dono único**: no perfil Servidor quem manda é a tarefa
  ONSTART/SYSTEM; o desktop é só contingência. `garantir` espera a sonda
  `/health` em vez de matar/substituir o daemon SYSTEM na corrida do logon
  pós-boot (que faria o servidor morrer no logoff), nunca mata processo
  SYSTEM e nunca faz `taskkill` em PID sem confirmar que é
  `PrintGestAPI.exe` — processo alheio na porta 8765 não é mais encerrado.
  Sem a tarefa, o comportamento anterior continua, com a mesma confirmação
  de identidade.
- Validador do instalador (`validar_regra_instalador.ps1`) ganha regra
  contra regressão: sem autostart HKA/HKLM no `[Registry]`, com limpeza do
  legado na atualização e na desinstalação.

---

## [0.6.45] - 2026-12-31 — Sync com DLQ, cursor e seq único (AUD-05)

### Corrigido

- **AUD-05 (#5) — sequência atômica por filial (RF-SY-10)**: o `seq` do
  outbox não nasce mais de `max(seq)+1` com corrida; um contador por
  filial (`sync_estado_filial`) é travado na transação de emissão e há
  constraint única `(filial_id, seq)`. A migration renumera duplicados
  pré-existentes preservando a primeira ocorrência, uuid e payload.
- **Evento completo (RF-SY-08)**: `schema_version`, `tentativas`,
  `status` (pendente/enviado/dlq), `ultimo_erro`,
  `proxima_tentativa_em` e `correlation_id`; linhas antigas migram com
  status derivado de `enviado_em`.
- **Retry por evento e DLQ (RF-SY-22..24)**: cada INSERT no consolidado
  roda sob savepoint — evento venenoso não derruba o lote. Erro
  transitório agenda nova tentativa em 1/2/5/15/30/60 min; erro
  permanente (SQLSTATE 22/23/42/28/0A) ou tentativas esgotadas move o
  evento para a DLQ persistente (`sync_dead_letter`) com motivo e
  payload filtrado pela whitelist, sem segredos.
- **DLQ operacional e replay**: endpoints admin para listar/exportar a
  DLQ (paginado), reprocessar item (auditado, idempotente pelo uuid) e
  replay por intervalo de seq (idempotente no consolidado pelo
  `ON CONFLICT (uuid)`). Leitura liberada em modo leitura;
  reprocessar/replay são escrita e seguem o guard 423 padrão.
- **Cursor e lacuna (RF-SY-13)**: cursor por filial avança só sobre
  seqs confirmados em ordem; seq ausente ou evento em DLQ bloqueia o
  avanço e a lacuna fica visível no status do sync e no diagnóstico
  (pendentes, DLQ, cursor, lacuna, último erro — sem payload).

### Testes

- Novos testes em `backend/tests/test_aud05_sync_dlq.py` (unicidade/
  concorrência de seq, classificação e backoff, ida para DLQ sem
  derrubar o lote, reprocessamento idempotente auditado, cursor/lacuna,
  replay por intervalo e migration com duplicados pré-existentes).

---

## [0.6.44] - 2026-12-31 — Backup agendado, validado e em qualquer licença (AUD-04)

### Corrigido

- **AUD-04 (#4) — backup deixou de depender de clique**: loop do servidor
  executa o backup diário no horário configurado por filial (padrão 02:00
  local, retenção 14 dias, semeado automaticamente na matriz quando não há
  config), uma vez por dia, com catch-up se o servidor subir depois do
  horário e nova tentativa espaçada (30 min) após falha — falha de backup
  nunca derruba o servidor. A rotação por retenção roda junto do backup.
  Opt-out consciente: `PRINTGEST_BACKUP_AGENDADOR_HABILITADO=false`.
- **RF-BK-05**: `POST /v1/plataforma/backup/executar` e `/rotacionar` seguem
  liberados em modo leitura/revogada; configurar backup e termo continuam
  bloqueados (423) como qualquer escrita.
- **Integridade**: após o `pg_dump -Fc`, o dump é validado com
  `pg_restore --list`; reprovado não conta como backup válido (arquivo
  renomeado `.dump.invalido` para suporte) e, sem `pg_restore` no servidor,
  o resultado sai sinalizado como não validado.
- **Destino/contingência (RF-BK-06/07)**: configurar destino exige existir
  e aceitar escrita; destino configurado (ex.: rede) indisponível, sem
  escrita ou sem espaço na hora do backup cai para a contingência local com
  log e aviso no resultado — a pasta de rede não é recriada em silêncio.
- **Disco (RF-DB-06..10) e alertas (RF-BK-14)**: status do backup expõe
  último backup válido, idade e alerta (>24h alerta, >72h ou nunca
  crítico) e o nível do disco do destino (alerta ≤20% ou <10GB, crítico
  ≤10% ou <5GB, bloqueio do backup <2GB livres); o diagnóstico autenticado
  carrega o mesmo resumo e o `/health` público só o nível do disco.
- **Proteção do dump**: arquivo com permissão 600 e diretório padrão 700
  onde a plataforma permite (POSIX); no Windows vale a ACL do instalador no
  diretório padrão. Não há criptografia do dump nesta versão — destino sob
  controle do operador continua sendo a proteção principal.

### Testes

- Novos testes em `backend/tests/test_aud04_backup.py` (limiares de disco,
  alertas 24/72h, agendador no horário/uma vez ao dia/catch-up/retry,
  contingência local, reprovação no `pg_restore --list`, backup sem
  validação sinalizado, bloqueio por espaço e backup liberado em modo
  leitura com o resto ainda em 423).

---

## [0.6.43] - 2026-12-30 — Licenciamento sem confiança cega no estado local (AUD-02)

### Corrigido

- **AUD-02 (#2) — o estado local de licença não é mais fonte de verdade**:
  `PRINTGEST_LICENCA_DESABILITADA=true` só tem efeito com
  `PRINTGEST_ENV=dev|test` explícito (backend e desktop); em
  `producao`/`local` a flag é ignorada com log de erro e o licenciamento
  vale normalmente. Sem `expira_em` (licença vitalícia/sem vigência), a
  instalação opera a partir da última validação online por no máximo
  `PRINTGEST_LICENCA_VIGENCIA_LOCAL_MAX_DIAS` (90) + tolerância — nunca
  "ativa para sempre" a partir da linha local; online, a revalidação
  periódica renova a janela. O cofre recusa gravar/ler segredo em texto
  puro fora de dev/test (sem DPAPI, a ativação falha com erro visível;
  linha legada/plantada sem `dpapi:v1:` não é credencial válida). Guarda
  de relógio (RF-RN-07): o último instante visto é persistido e retrocesso
  acima de 10 min não prolonga a licença. Contrato B: com chave pública
  conhecida, a assinatura RS256 do token é verificada antes de persistir
  (token inválido não ativa/renova) e o token verificado é guardado.

### Testes

- Novos testes em `backend/tests/test_aud02_licenciamento_local.py` (flag em
  produção, teto sem `expira_em`, cofre em texto puro, retrocesso de
  relógio e assinatura RS256 válida/inválida); testes de licença vitalícia
  e da flag do desktop atualizados para o novo comportamento.

---

## [0.6.42] - 2026-12-30 — Defaults seguros e endpoints de licença (AUD-01/AUD-03)

### Corrigido

- **AUD-01 (#1) — defaults de desenvolvimento não chegam mais ao cliente**:
  `PRINTGEST_ENV` default é `producao` (fail-closed) e `local` é tratado como
  produção pelo guard anti-defaults; o empacotador força
  `PRINTGEST_ENV=producao` e `PRINTGEST_ADMIN_INICIAL_PRIMEIRO_ACESSO=true`.
  Não existe senha de fábrica no código: o admin nasce sem senha (primeiro
  acesso é o default) e o servidor recusa subir com senha inicial ausente ou
  de fábrica fora de `test`. `/docs`/`/openapi.json` só em dev/test explícito
  ou com `PRINTGEST_DOCS_HABILITADAS=true`. O LEIA-ME do pacote não anuncia
  mais senha de fábrica.
- **AUD-03 (#3) — endpoints de licença**: `POST /v1/licenca/ativar` e
  `/renovar` exigem sessão de administrador quando já há licença ativada ou
  usuários com senha definida (sem autenticação só na instalação virgem),
  com rate limit por IP de 5/min (RF-AT-07) e registro de tentativas
  negadas/falhas. `GET /v1/licenca` sem sessão devolve só a situação mínima
  da tela de ativação — sem CNPJ, razão social, plano, validade, uso de
  ativações ou último erro; com sessão, a situação completa.

- **CI Backend Tests (falha pré-existente, também na `main`)**: filtros de
  exclusão lógica invertidos escondiam agendamentos e O.S. ativas das
  listagens (`ativo.is_(excluidos)`); o envio ao consolidado detectava a
  coluna `empresa_id` em qualquer tabela do schema (não só em
  `evento_sync`) e o script de leitura não garantia a coluna que o trigger
  lê; `data_venda`/`hoje` da listagem de O.S. usavam a data do servidor
  (UTC) em vez do dia local da gráfica. Na suíte, o keep-alive pingava o
  banco da instalação (não o de teste) e cascateava 503 após 120s —
  desligado no `conftest`, com cobertura própria mantida. Helpers de teste
  que criam filial de destino usavam `Empresa.first()` sem `ORDER BY`:
  após os testes multitenant criarem outras empresas, o Postgres devolvia
  uma empresa de outro inquilino e a transferência tomava 403 — ordenação
  determinística pela empresa do bootstrap. Reproduzindo o CI fielmente
  (Python 3.11, Postgres 14, UTC): `consolidacao_leitura.sql` usava
  `security_invoker` (PG 15+) e falhava inteiro no PG 14 do CI — agora a
  opção é ligada só onde o servidor suporta, preservando a RLS no Neon;
  `data_emissao` da O.S. vinha de `current_date()` do banco (UTC) em vez
  do dia local, e o teste do dashboard não contava as O.S. do dia na
  definição única de venda.

### Testes

- Novos testes em `backend/tests/test_aud01_aud03.py` (defaults, guard,
  docs, 401/403, instalação virgem, situação pública e rate limit);
  suítes de licenciamento/multitenant autenticadas como admin.
- Testes pré-existentes alinhados ao comportamento deliberado (sessão por
  inquilino, PV2 de projetos, 400 para cliente inexistente na O.S.,
  ranking paginado, dia local) — suíte backend completa verde localmente.

---

## [0.6.41] - 2026-12-21 — Otimização de Performance da Tela de Projetos

### Adicionado

- **Novo endpoint `/v1/projetos/quadro-completo`**: retorna quadro + cartões em uma única chamada API, reduzindo 50% da latência de carregamento da tela de Projetos.

### Alterado

- **PaginaProjetos** (`desktop/printgest/ui/modulos/projetos.py`): usa novo endpoint consolidado para carregamento
- **Backend**: schema `QuadroCompletoOut` para resposta consolidada

### Testes

- 28 testes do frontend passando
- Novos testes para endpoint consolidado

### Validação

- Backend: ruff + mypy verdes
- Desktop: todos testes verdes

## [0.6.40] - 2026-12-20 — Tamanho do instalador e notificação em modal

### Alterado

- **Limite de download do instalador elevado de 200 MB → 400 MB**: o Setup do
  SERVIDOR carrega o PostgreSQL embarcado (~266 MB) e era recusado com
  "Instalador excede o tamanho permitido"; a estação (~39 MB) segue tranquila.
- **Notificação de atualização em modal** (0.6.40): o banner da central de alertas
  continua disponível, mas ao abrir o aviso um `DialogoAtualizacao` modal é
  exibido com título, melhorias e botões *Depois / Ver release / Instalar*. O
  modal é aberto **uma vez por versão na sessão** e mantém a entrada na central
  (fechar o modal não perde o aviso).

## [0.6.39] - 2026-12-20 — Correções da auditoria por protocolos (caixa, posse, TLS, corridas) e bootstrap no Windows

### Corrigido (prioridades da auditoria)

- **Fechamento automático de caixa com escopo de inquilino**: o serviço
  agora filtra por `criterio_filial` e trava as linhas (`FOR UPDATE`); o
  loop das 23:00 itera as filiais do inquilino (antes fechava o caixa aberto
  de TODAS as empresas do banco compartilhado).
- **Primeiro acesso legado sem código de posse**: conta sem código recebe
  401 acionável (“solicite à gerência a geração do código”) em vez de
  definir senha; código expirado tem mensagem própria (não conta falha); o
  bootstrap emite código para admin pré-código pelo log do servidor.
- **API exposta na LAN sem TLS**: o servidor recusa subir com bind
  não-loopback e `PRINTGEST_TLS` desligado.
- **Corridas**: `FOR UPDATE` no cancelamento de venda (estorno duplo de
  estoque/caixa) e na baixa de consumo; lock da OS + `IntegrityError`→409 na
  numeração de versões da arte.
- **Credenciais versionadas**: `neon.ts` removido do repositório
  (as chaves devem ser rotacionadas no provedor).

### Alterado

- **Inicialização com o Windows por padrão** (`HKCU\...\Run` criada pelo
  instalador), desligável em Personalização → “Iniciar o PrintGest junto
  com o Windows”; a escolha é respeitada a cada boot (nunca religa sozinha)
  e nada é gravado no registro em desenvolvimento.
- **Diálogo de primeiro acesso**: código da gerência apresentado como
  obrigatório; erro de código foca o campo certo.
- **“Gerar código 1º acesso”**: habilitado sempre que a conta está em
  primeiro acesso (cobre código expirado, que a API rotaciona).
- **Banner de atualização**: data no formato brasileiro (`dd/mm/aaaa`),
  notas vindas da seção do CHANGELOG da versão (fallback: nota do papel),
  um único botão de release (removido “Mais informações”, que repetia a
  ação) e notas em `QLabel` selecionável sem foco (banner mais compacto).

### Validação

- Backend: ruff + mypy verdes nos arquivos alterados; testes novos/atualizados
  em `test_auth` (primeiro acesso legado) e `test_escopo_tenant`
  (fechamento de caixa sem vazar inquilino) rodam no CI com PostgreSQL.
- Desktop: `test_atualizacao` (31), `test_inicializacao` (4), `test_login` e
  `test_financeiro` (22) verdes.

## [0.6.38] - 2026-12-20 — Velocidade das telas e movimentação de cards (Projetos)

### Corrigido

- **N+1 na listagem de cartões**: a serialização disparava ~6 SELECTs por
  cartão (responsável, membros, etiquetas, 2 COUNTs de checklist e
  comentários) e a tela pede até 1000 de uma vez. Agora membros, etiquetas,
  progresso de checklist (1 COUNT com FILTER) e comentários vêm em consultas
  em bloco por `cartao_id IN (...)` — de milhares de queries para ~5 por
  carga do quadro.
- **Fila de rede do desktop virou pool de 3 workers**: com um único
  `QThread`, cada requisição esperava todas as anteriores (abrir Projetos =
  2 RTTs em série + tudo à frente na fila; uma requisição travada segurava as
  demais por até ~25 s com o timeout). A entrega continua na thread
  principal; a fila por pedido é em rodízio.
- **Movimentação de card sem recarga total**: o PATCH de mover devolve o
  cartão atualizado e ele é aplicado no estado local, redesenha só o quadro
  (antes o arrasto descartava a resposta e refazia GET quadro + GET cartões
  inteiros, com o N+1 acima, e o card “voltava” à origem até a resposta).
- **`DialogoListas` não bloqueia mais a UI**: o GET do quadro era executado
  sincronamente na thread da interface ao abrir/alterar listas; agora passa
  pela fila. E a página recarrega uma única vez ao fechar o diálogo (antes
  cada alteração interna disparava um GET duplicado).
- **Mover card concorrente**: a lista de destino é travada
  (`SELECT ... FOR UPDATE`) até o commit — dois arrastos simultâneos não
  calculam mais a mesma posição fracionária.
- **`obter_quadro` não comita mais a transação do chamador**: a semeadura do
  quadro pode só `flush` (`semear_persistindo=False`), respeitando o contrato
  de `sincronizar_cartao_da_os` (“não comita”).

### Validação

- Backend: ruff + mypy verdes (`projetos_service`); desktop: 37 testes verdes
  (tarefas/projetos/logging). Suíte completa no CI com PostgreSQL.

## [0.6.37] - 2026-12-20 — Diagnóstico de banco honesto + quick wins da auditoria

### Corrigido (evidência: logs da homologação de 20/12)

- **503 distingue banco inacessível de banco de outra versão**: quando o
  banco responde mas as migrações não são reconhecidas
  (`Can't locate revision identified by '...'`), a mensagem agora diz que o
  banco está em versão mais nova que o aplicativo e pede para **atualizar o
  PrintGest deste computador** — antes dizia "sem acesso ao banco, verifique
  a internet" com o banco respondendo. O motivo (`conexao`/`migracao`) é
  classificado no startup e no loop de reconexão.
- **Falha de migração logada com causa**: o aviso a cada 60 s agora usa
  `logger.exception` (antes só "migrations/bootstrap falharam", sem stack).
- **Modal do desktop não culpa o daemon quando ele respondeu**: com status
  HTTP no erro (o daemon respondeu 503), a dica passa a ser "o servidor
  respondeu HTTP 503, tente novamente quando restabelecer" em vez de
  "verifique se o daemon (127.0.0.1:8765) está em execução".

### Corrigido pela auditoria por protocolos (quick wins)

- **PDF de Relatórios**: `QApplication` importado no módulo (era `NameError`
  ao clicar em exportar PDF).
- **`sys.excepthook` protegido**: `traceback.print_exception` só roda com
  `stderr` disponível (em build `console=False` era `None` e o diálogo de
  erro podia se perder).
- **Removidos**: módulo sombreado `desktop/printgest/core/dominio.py`,
  imports mortos de `QColor` (ativação, relatórios, PDV) e `global`
  desnecessário em `tarefas.py`.
- **Exceções silenciosas agora logadas**: integração fiscal, envio de sync,
  cofres de integrações/sync ilegíveis e cálculo de saldo/contadores na tela
  de OS; parse de data da OS restrito a `ValueError`.

### Observação operacional

O servidor de homologação estava com a 0.6.30 instalada contra um banco já
migrado por versão mais nova; a correção da instalação é executar o instalador
atualizado (os arquivos do banco são preservados).

### Validação

- Backend: ruff + mypy verdes; import smoke OK. Desktop: 90 testes verdes
  (relatórios/OS/cotações/atualização/clientes/produtos).

## [0.6.36] - 2026-12-19 — Pendências restantes aplicadas (cotações, arte/link, cancelamento)

### Corrigido

- **Cotação em OS finalizada**: selecionar/lançar cotação em OS ENTREGUE,
  CANCELADA ou CONVERTIDA é recusado (400); cotação com `validade` vencida
  não é mais selecionável; o fornecedor precisa ser do inquilino/filial e
  estar ativo.
- **Rastreio terceirizado acompanha a cotação**: trocar a cotação selecionada
  atualiza `cotacao_id`/previsão do rastreio (sem apagar retorno ou
  conferência já registrados) e preenche o `pedido_compra_id` do pedido
  gerado na conversão.
- **Ciclo do pedido de compra fecha**: ao receber o pedido por completo, o
  rastreio terceirizado ligado às cotações do pedido recebe `data_retorno`.
- **Link público de prova**: apenas um link vivo por OS (gerar outro revoga o
  anterior), botão **Revogar link** no diálogo de Arte +
  `DELETE /v1/os/{id}/arte/link`, e a exclusão da OS invalida os links. O
  token em claro não é mais atribuído ao objeto ORM após o commit (um flush
  posterior o persistiria).
- **Upload de arte**: lê no máximo o limite + 1 byte antes de recusar por
  tamanho (antes carregava o arquivo inteiro na memória).
- **PUT da OS em produção/pronta**: só observações e prazo de entrega são
  alteráveis (itens, valores e sinal já foram executados).
- **Cancelamento da OS estorna o financeiro**: títulos em aberto
  (saldo devedor) são cancelados; a entrada do sinal no caixa recebe uma
  SAÍDA de estorno quando o caixa ainda está aberto (caixa fechado fica para
  a conferência, mesmo padrão do cancelamento de venda); pedidos de compra
  em aberto da OS são cancelados. O material já baixado da produção **não**
  volta ao estoque (consumo físico ocorreu). Os saltos de etapa do `PATCH
  status` seguem permitidos por design (há testes que os fixam).
- **Conversão orçamento→OS serializa** o orçamento com `FOR UPDATE` no
  banco (duas conversões concorrentes não geram duas OS do mesmo orçamento).
- **Preço de item terceirizado não é sobrescrito pelo cliente**: com
  snapshot da cotação gravado, o PUT ignora `valor_unitario` do payload e
  mantém o VO do servidor (quantidade/desconto continuam editáveis).
- **Filtros** `atrasada`/`entrega_hoje` aceitam `false` explícito.
- **Desktop**: F7 (avançar), F8 (cancelar) e F11 (arte) agora são atalhos
  reais na OS (o rótulo era só dica visual); o status derivado da arte
  sincroniza o cartão do quadro de Projetos.

### Ainda futuro (decisão de produto)

- Consumo do link público pelo relay (D-03) e devolução de estoque em
  cancelamento de OS (não aplicável ao consumo de produção).

### Validação

- Backend: ruff + mypy verdes nos arquivos alterados; import smoke OK.
  Desktop: 138 testes verdes (cotações/clientes/produtos/agendamento/
  atualização/rede/conexão). Suíte de banco completa no CI com PostgreSQL.

## [0.6.35] - 2026-12-19 — Pendências do CHANGELOG revisadas (OS, fichas, repetição)

### Corrigido

- **Fichas de consumo duplicadas**: criar ficha com vigência sobreposta para o
  mesmo produto+insumo é recusado (409) — cada ficha vigente somava custo e
  consumo previsto em dobro. Encerrar ficha já encerrada é recusado (400):
  antes o encerramento regravava `vigencia_fim` para agora e uma ficha
  vencida voltava a valer.
- **Repetir pedido preserva cliente avulso e sinal**: a OS repetida copia
  `cliente_nome_avulso`, `valor_sinal` e `forma_sinal` da origem (antes
  nascia sem cliente quando a origem era avulsa) e `RepetirIn` aceita
  `pagamento_confirmado`, com o mesmo tratamento de adiantamento/saldo da
  criação.
- **Edição de OS não apaga histórico de produção**: o PUT recusa remover
  item que tem consumo baixado (`os_item_consumo.baixado_em`) ou
  terceirização registrada — o cascade apagaria esse histórico sem estorno.
- **Conversão orçamento→OS copia `preco_snapshot`**: a OS convertida mantém
  a explicação da regra de preço aplicada no orçamento (as cotações seguem no
  orçamento de propósito, como histórico de auditoria).

### Pendências revisadas (lista "Conhecido" do 0.6.33)

- **Resolvidas aqui**: fichas duplicadas; repetir perdendo avulso/sinal;
  remoção de itens executados no PUT; snapshot na conversão.
- **Seguem abertas (dependem de regra de negócio ou desenho novo)**:
  `PATCH status` não estorna caixa/estoque/pedido de compra ao cancelar e
  aceita saltos de etapa; a arte altera status por fora do PATCH; link
  público de arte não tem consumo/revogação e sobrevive à exclusão da OS;
  ciclo do pedido de compra (recebimento → terceirizado) não fecha; cotações
  ainda selecionáveis em OS finalizada e o rastreio terceirizado não muda ao
  trocar a cotação; upload de arte lê o arquivo inteiro antes de validar o
  tamanho; PUT ainda edita cabeçalho de OS em produção/pronta; no desktop,
  F8/F7/F11 são dica visual e a grade usa fatores fixos para terceirizado.

### Validação

- Backend: ruff + mypy verdes; testes novos seguindo o padrão da suíte
  (`test_producao`: ficha duplicada 409 e encerrar duas vezes 400;
  `test_os`: repetir preserva avulso) — execução completa no CI com
  PostgreSQL. Import smoke dos módulos alterados OK.

## [0.6.34] - 2026-12-19 — Versionamento SemVer 2.0.0 completo (pré-release no pipeline)

### Alterado

- **Comparação de atualização na precedência oficial do SemVer**:
  `desktop/printgest/core/atualizacao.py` passa a usar
  `shared.versao.comparar` (implementação única do produto) em vez de
  descartar o sufixo. `1.0.0-alpha < 1.0.0-alpha.1 < 1.0.0-alpha.beta <
  1.0.0-beta < 1.0.0-beta.2 < 1.0.0-beta.11 < 1.0.0-rc.1 < 1.0.0`
  (cadeia de exemplo da própria especificação), build metadata ignorado
  (§10) e o caso especial de "promoção" removido — `0.6.34 > 0.6.34-beta.1`
  é consequência natural da regra.
- **Pré-release no pipeline de build**: `scripts/empacotar.ps1` ganhou
  `-PreRelease <sufixo>` (ex.: `-PreRelease beta.1`). Com ele a versão
  embutida no executável, o nome do Setup e o manifesto saem como
  `X.Y.Z-beta.1` (SemVer §9), enquanto os arquivos-fonte mantêm o núcleo
  `X.Y.Z` validado pelo `validar_versao.py`. O sufixo é lido por
  `printgest/__init__.py` de um módulo gerado (`_versao_build.py`,
  ignorado no Git) criado e apagado pelo próprio empacotar. `-PreRelease`
  com `-Tipo release` é recusado (release é a versão final).
- **`scripts/validar_versao.py`** aceita a tag do release como
  `vX.Y.Z` **ou** pré-release `vX.Y.Z-<pre>` do mesmo núcleo (antes exigia
  a tag exata e uma beta teria tag divergente).

### CHANGELOG revisado

- Estrutura conferida por script: 98 seções, sem versão duplicada, ordem
  estritamente decrescente e todas as tags `v0.6.x` com seção
  correspondente (a seção `[Não publicado]` é histórica e já está anotada
  como incorporada à 0.6.0).

### Validação

- Desktop: `test_atualizacao` verde (31 testes, incluindo a cadeia oficial
  do SemVer, promoção pré-release → final e build metadata). `validar_versao`
  confere tag pré-release (`--tag v0.6.33-beta.1` OK) e recusa tag de outro
  núcleo (`v0.7.0` FALHA, como esperado).

## [0.6.33] - 2026-12-19 — Revisão dos endpoints de OS e interligações

### Corrigido

- **Isolamento no caminho de item** (cotações, terceirizado, arte, consumo):
  as sub-rotas de OS passam a exigir OS existente, **ativa** e do inquilino,
  e item **pertencente àquela OS**. Antes o `os_id` da rota era ignorado (um
  id arbitrário alcançava item de outra OS) e OS excluída continuava
  operável por essas rotas.
- **Referências da OS validadas** na criação/edição: cliente, vendedor,
  atendente e produtos dos itens precisam existir no inquilino/filial e
  estar ativos — id de outro inquilino era gravado e o nome alheio vazava
  na resposta. Cliente excluído não inicia OS.
- **PUT /v1/os**: cliente cadastrado e nome avulso não coexistem; erro de
  integridade traduzido; sincronização do quadro best-effort após o commit
  (falha do quadro não derruba mais a edição).
- **Seleção de cotação** que deixaria o total negativo responde 400
  explicativo (antes 500 do CheckConstraint).
- **Dashboard**: link de prova de OS excluída não conta mais como arte
  pendente.
- **Notificação de atualização**: release latest notifica instalações
  pré-release E latest; a promoção de `X.Y.Z-beta` para `X.Y.Z` final é
  reconhecida como atualização. Só o manifesto de tipo pré-release
  (beta/alpha) não notifica.

### Corrigido no desktop

- **Grade de itens preserva o item ao editar**: envia o `id` (o backend
  mescla por ele) e mantém snapshot/estado da cotação; sem VF informado não
  zera mais o preço de item já cotado (antes o item era apagado pelo
  cascade e recriado, perdendo cotações e rastreio).
- **Terceirizado** de item ainda não salvo avisa “salve antes” em vez de
  estourar KeyError.
- **“Excluídos (recuperar)”** só aparece para gerente/admin (o backend
  exige GERENTE; operador recebia 403).

### Conhecido (não corrigido nesta versão)

- Conversão orçamento→OS não copia cotações/snapshot/terceirizado e o ciclo
  do pedido de compra não fecha; `PATCH status` não estorna caixa/estoque e
  a arte muda status por fora dele; repetir/refação perdem cliente
  avulso/sinal; PUT permite editar OS em produção/pronta; link público de
  arte sem consumo/revogação; fichas de consumo duplicadas.

### Validação

- Backend: ruff + mypy verdes nos arquivos alterados; suíte completa no CI
  (PostgreSQL). Desktop: 130 testes verdes no conjunto afetado +
  `test_atualizacao` (30, incluindo promoção pré-release → final).

## [0.6.32] - 2026-12-18 — Exclusão com apresentação de exclusão e recuperação pelo suporte

### Alterado

- **Exclusão é exclusão na UI, desativação no banco**: o diálogo deixa de
  dizer "Desativar" — pergunta **“Excluir ‘X’?”** (O registro sai das
  consultas… apenas o suporte pode recuperá-lo), com botões **Sim/Não**
  (antes Yes/No em inglês), e o retorno é “Registro excluído com sucesso”.
- **OS/orçamento ganharam exclusão lógica própria** (`ordem_servico.ativo`
  + migração `e9a1b2c3d4e5`): `DELETE /v1/os/{id}` não é mais cancelamento
  nem apagamento físico — a OS some da lista, detalhe e edição (404) e da
  conversão/repetição/refação/arte; `POST /v1/os/{id}/restaurar` (gerente+)
  recupera. A lista aceita `?excluidas=true` para a visão de recuperação.
- **Cancelar ≠ excluir**: o botão F8 “Cancelar Projeto” volta a cancelar o
  fluxo (`PATCH status=cancelado`, registro visível no filtro Canceladas) em
  vez de chamar o DELETE.
- **Agendamento**: `DELETE` agora desativa (antes apagava de vez) e
  `POST /v1/agendamento/{id}/restaurar` recupera; lista aceita
  `?excluidos=true`.
- **Cadastros do CRUD genérico** (clientes, fornecedores, produtos,
  serviços, categorias, plano de contas…): `GET ?excluidos=true` lista a
  lixeira e `POST /v1/{entidade}/{id}/restaurar` (gerente+) recupera. A
  busca/listagem padrão continua só com ativos.
- **Desktop**: tela de OS e dos cadastros acima ganharam a visão
  **“Excluídos (recuperar)”** — nela o botão de ação vira **Recuperar** e a
  linha não abre no formulário (excluída é invisível ao detalhe).

### Validação

- Backend: ruff + mypy verdes nos arquivos alterados; testes atualizados
  para o novo contrato (`test_os`: cancelar via PATCH, exclusão lógica
  invisível e recuperável, entregue excluível; `test_cadastros`: lixeira e
  restauração de cliente) — a suíte completa roda no CI com PostgreSQL.
- Desktop: 73 testes verdes (clientes/produtos/agendamento/cotações);
  `test_os.py` não roda neste ambiente (aborta no Qt offscreen também no
  HEAD sem mudanças — problema pré-existente do ambiente).

## [0.6.31] - 2026-12-18 — PDV: colunas monetárias legíveis e pagamento alinhado

### Corrigido

- **Grade de itens sem valores elididos** (`0...`/`R...` na captura): as
  colunas Unit./Desc./Total tinham largura congelada no `sizeHint` da
  primeira linha ("0,00") na primeira passagem do `_limitar_colunas` e
  nunca mais cresciam. Agora têm larguras-alvo fixas (44/56/104/104/120px —
  "#" / Qtd / Unit. / Desc. / Total) que cabem "R$ 9.999,99"; a compressão
  em janela estreita respeita pisos por coluna (96/84/84/48) em vez de
  espremer tudo a 40px. A descrição continua absorvendo o restante.
- **Botão remover inteiro**: coluna de remoção de 34px → **40px** (o botão
  é 40×40; antes aparecia cortado, "meio ícone").
- **Painel de pagamento mais largo** (mín. 340→360px, máx. 380→400px):
  "Cartão de Crédito" não cai mais sozinho na segunda linha e
  PIX/Boleto/Fiado ganham largura tocável.
- **Troco alinhado**: valor do troco alinhado à direita na célula (não fica
  flutuando no meio quando Parcelas ocupa a coluna vizinha) e altura mínima
  de 40px como os demais campos.
- **Valor recebido × Desconto com larguras iguais**: conferido 234×234px no
  painel — antes os `CampoValor` vizinhos divergiam.

### Validação (beta)

- `test_venda_balcao_layout` verde (17 testes, 5 resoluções: sem rolagem
  horizontal, soma das colunas ≤ viewport, toggles inteiros no painel);
  captura offscreen 1920×1080 conferida (colunas
  44/746/56/104/104/120/40; campos de valor simétricos). Os dois setups são
  compilados no build desta versão.

## [0.6.30] - 2026-12-14 — Wizard do instalador limpo por papel

### Corrigido

- **Tela do Servidor sem controles de estação**: o bloco TLS
  ("Conexao HTTPS/TLS com o servidor", certificado público e PIN) aparecia
  desabilitado na página do servidor — agora é **ocultado** por completo
  nesse papel (e, na estação com TLS desligado, certificado/PIN somem junto).
  A página do servidor mostra só o atendimento em rede e o CNPJ.
- **Layout compactado nos builds por papel**: sem os radios de papel, os
  campos sobem para o topo (antes ficava um vão grande entre o título e o
  primeiro campo).
- **Sem página de destino** (`DisableDirPage=yes`): a pasta é fixa em
  `Program Files\PrintGest`; some o prompt genérico "A Pasta Existe" do Inno
  ao atualizar/trocar de papel na mesma máquina — nesse caso quem fala é a
  guarda de papel, com a instrução de desinstalar o papel atual.

### Validação (beta)

- Validador do instalador OK (compilação ISCC do `[Code]` com a nova
  visibilidade/posições); os dois setups compilados no build desta versão.

## [0.6.29] - 2026-12-14 — Ícone escuro restrito ao desktop da Estação + guia de marca

### Corrigido

- **Setup volta ao ícone padrão nos dois papéis**: o ícone escuro da estação
  vale **somente** para o executável do desktop dela (atalho, barra de
  tarefas, Explorer, janela do app, desinstalador). O `SetupIconFile` do
  instalador da Estação volta a ser o `printgest.ico` azul, igual ao do
  servidor (a 0.6.28 havia escurecido também o setup).
- **Janela em execução na estação** usa o SVG escuro
  (`icone_printgest()` por papel): antes o `setWindowIcon` era sempre azul,
  ignorando o ícone embutido no build da estação.

### Adicionado

- **`docs/guia_integracao_marca.md`** — inventário dos assets oficiais
  (ícone, símbolo, logos horizontal/mono/negativo), cores, tabela de ícone
  por papel/superfície, como regenerar os `.ico`, regras de uso e
  verificação pós-build. Os demais logos/ícones ficam **mantidos** como
  estavam (os arquivos entregues trazem metadados C2PA; a arte é idêntica à
  do repo, que guarda as versões limpas).
- `desktop/tools/gerar_ico.py` gera **os dois** `.ico` (servidor e estação)
  numa execução só, pelo rasterizador Qt.

### Validação (beta)

- Testes de ícone verdes (janela azul no servidor × tile `#0F1B2D` na
  estação); validador do instalador OK; os dois setups compilados no build
  desta versão com ícones conferidos (setup igual nos papéis, exe distinto).

## [0.6.28] - 2026-12-14 — Ícone próprio da Estação

### Adicionado

- **Ícone da Estação** (`printgest-estacao-icone.svg` / `.ico`, tile escuro
  `#0F1B2D`): o setup da Estação usa o `.ico` próprio no `SetupIconFile` e o
  build do desktop passa a ser **por papel** — servidor com
  `printgest.ico`, estação com `printgest-estacao.ico` embutido no
  `PrintGest.exe` (atalho, barra de tarefas, Explorer e desinstalador
  mostram o ícone do papel da máquina). O empacotar compila o desktop duas
  vezes em stagings próprios (`dist-servidor`/`dist-estacao`) e o `.iss`
  recebe o staging do papel via `/DDistPrintGest`.

### Validação (beta)

- Validador do instalador OK; os dois setups são compilados no build desta
  versão (`-Modo ambos`) com os ícones extraídos e conferidos distintos.

## [0.6.27] - 2026-12-14 — Estação instala com TLS: PIN completo, certificado exportável e guarda de papel

### Corrigido

- **PIN SHA-256 completo no Diagnóstico** (antes `a8a0e642…4ab6`): o backend
  já enviava os 64 hex; quem truncava era o desktop. Tela e "Copiar
  diagnóstico" agora mostram o fingerprint inteiro — é público (não é
  segredo) e é o valor que o instalador da estação exige.
- **Exportar certificado público (.crt) e Copiar PIN** em Configurações ▸
  Diagnóstico do servidor: o diagnóstico passa a trazer o PEM público
  (`tls_certificado`; a chave privada nunca sai do servidor) e dois botões
  novos entregam o par certificado+PIN para o instalador da estação, sem
  passear pela pasta restrita `PrintGestAPI\tls\`.
- **Wizard da estação valida antes de avançar**: endereço loopback
  rejeitado na hora; com TLS ligado, certificado precisa existir e PIN
  precisa ser 64 hex — tudo no `NextButtonClick`. Antes a checagem só
  existia no fim da instalação, depois de gravar `modo.txt='estacao'` e
  remover a tarefa: campo em branco deixava a estação sem `.env`, bootando
  como servidor local (`127.0.0.1:8765`) e caindo no erro genérico
  HTTP×HTTPS da abertura (homologação Kurosaki).
- **Guarda de papel na mesma pasta**: Servidor e Estação compartilham
  `AppId`/pasta de propósito (upgrade no lugar), mas instalar um papel por
  cima do outro agora **aborta** em `PrepareToInstall` com instrução de
  desinstalar o papel atual — nada de máquina convertida pela metade com
  binários órfãos do outro papel. Títulos do wizard por papel
  ("Instalacao da Estacao" / "Instalacao do Servidor").
- **Erro de protocolo acionável**: estação falando HTTP (instalada sem TLS)
  contra servidor HTTPS agora ouve "reinstale a estação com certificado+PIN"
  em vez de "atualize as versões" (`mensagem_erro_protocolo` na abertura e
  na tela Conectar ao Servidor).

### Validação (beta)

- Desktop: suítes conexao/plataforma/rede/tls/main verdes (68 testes —
  incluindo PIN completo na tela/cópia, exportação do `.crt`, copiar PIN e
  a nova mensagem); backend: `test_tls_local` verde local, diagnóstico com
  os campos novos (suíte completa com PG roda no CI). Validador do
  instalador OK (compilação ISCC do `[Code]` com guarda/títulos/validação).

## [0.6.26] - 2026-12-14 — Instaladores separados por papel (Servidor × Estação)

### Adicionado

- **Dois instaladores**: `PrintGest-Servidor-Setup-*.exe` (desktop + API +
  PostgreSQL embarcado + template/autostart/firewall) e
  `PrintGest-Estacao-Setup-*.exe` (**só o desktop** — sem daemon, sem
  PostgreSQL: nada para subir local por engano numa estação). Ambos saem do
  mesmo `PrintGest.iss` com `/DModoInstalacao=servidor|estacao`; o wizard
  abre já no papel do setup (radios ocultos, campos do papel visíveis) e a
  atualização silenciosa segue o papel compilado, não o marcador anterior.
  `-Modo unico` no empacotar volta ao setup único com wizard (dev). Mesmo
  `AppId`/pasta dos dois — um reconhece a instalação do outro como upgrade.
- **Manifesto por papel**: `latest-servidor.json` e `latest-estacao.json`
  (+ alias `latest.json` = servidor para desktops antigos). O desktop lê o
  manifesto **do seu papel**, valida que o `arquivo` é dele (nunca cruza) e
  a estação volta a verificar/baixar atualização — pelo instalador dela.
- **Estação nunca sobe daemon local**: `_preparar_daemon` retorna cedo em
  modo estação (a guarda existia só no chamador) — com o instalador de
  estação sem API/PG, caminho duplamente fechado.

### Corrigido

- **Bind do servidor forçado em loopback por ambiente herdado**: o daemon
  empacotado expurga `PRINTGEST_API_URL`/`PRINTGEST_MODO_ESTACAO` herdados
  do processo pai quando eles não estão no `.env` vizinho ao
  `PrintGestAPI.exe` (o diagnóstico mostrava `0.0.0.0` mas ninguém na LAN
  conectava). O log de subida agora nomeia o host resolvido de forma
  consistente e **avisa em destaque** quando o modo estação é detectado no
  serviço.

### Validação (beta)

- Desktop: suítes afetadas verdes (tema/main/login/conexão/atualização —
  incluindo manifesto por papel, rejeição cruzada e guarda de estação no
  `_preparar_daemon`); backend: unitários puros verdes, ruff/mypy verdes.
  Validador do instalador OK (compilação ISCC do `[Code]` + asserções de
  tarefa/ACL/manifestos). Os dois setups são compilados no build desta
  versão (`-Modo ambos`).

## [0.6.25] - 2026-12-14 — Seção Faturamento da Home revisada

### Corrigido

- **Estado vazio do gráfico não ocupa mais a altura das barras**: sem
  vendas no período, o container colapsa para 0, a linha de base some e o
  card sai do mínimo de 220px (volta ao abrir dados na recarga seguinte) —
  o "Sem vendas nos últimos N dias" fica logo abaixo da legenda, sem o vão
  vazio anterior.
- **Total do período no cabeçalho do card**: rótulo "Realizado no período:
  R$ …" (soma `Decimal` da série realizada) ao lado da legenda, em vez de
  obrigar a abrir Relatórios para ler o número.
- **Legenda com amostras nas cores das barras** (quadrado `primary` +
  contêiner tracejado para o previsto, via QSS tokenizado) em vez dos
  glifos monocromáticos; amostras e barras acompanham Claro/Escuro.
- **"Hoje" do divisor pelo fuso local** (`astimezone()` do sistema) em vez
  de `date.today()` ingênuo.

### Validação (beta)

- `test_dashboard`/`test_theme`/`test_main`/`test_conexao_servidor` verdes
  (58 testes, ordem da suíte), incluindo regressões do estado vazio
  (container/linha de base colapsados, total vazio) e do estado populado
  (altura 120 restaurada, total 245 no rótulo) e do item Tema no menu do
  usuário.

## [0.6.24] - 2026-12-13 — Relatórios U2, definição única de venda e fechamentos da auditoria

### Adicionado

- **Relatórios de Vendas refeito (U2)**: intervalo De/Até com presets,
  comparação com o período anterior (total + variação), gráfico de barras
  (atual × anterior) com clique para o **detalhe do dia** (balcão e OS) e
  exportação **PDF e Excel** geradas localmente — disponíveis também em
  modo leitura. PDF sai sempre em tema claro via `temporary_light()`.
- **Definição única de venda** em `relatorios_service._receita_por_dia`:
  balcão `OK` por `data_venda` + OS firmadas (`tipo=os`, fora
  cancelada/convertida) por `data_emissao` — usada por dashboard e
  relatórios (antes a OS não somava receita).
- **Fuso configurável** (`PRINTGEST_FUSO_HORARIO`, padrão
  America/Sao_Paulo): “hoje” e o início dos rankings usam `hoje_local()`.
- **Paginação real** em clientes/serviços (`offset` + `total` de verdade no
  meta) e comparador de totais do desktop em `Decimal` (sem `float()`).
- **Gerar código para conta legada**: badge “Pendente (sem código — legado)”
  na gestão de usuários e botão admin que emite/rotaciona o código de
  posse (hash+7 dias, exibido uma vez) via
  `POST /v1/usuarios/{id}/gerar-codigo-primeiro-acesso` — fecha a janela
  pública das contas pré-P1 gradualmente.
- **Vínculo de empresa do gestor** (`usuario.empresa_id`, migration com
  backfill por filial): gestor com empresa definida só autentica no próprio
  tenant; legado sem vínculo segue a regra transitória do gestor único
  restrita ao tenant resolvido. Sessão existentes conferem o vínculo a
  cada requisição.
- **Consolidado**: `empresa_id`/`filial_id` em `consolidado.mestre` (trigger
  propaga do evento), RLS `FORCE` com policies por tenant/filial em
  `mestre` e `cliente_conflito_resolucao`, view de vendas ignorando eventos
  de cancelamento, conexão avisa logando quando a URL é de papel owner, e
  descida de mestres filtra pela empresa resolvida.
- **Cooldown também no ativar manual** (10s, contratos B e C) para o
  endpoint público não martelar o RedGest.
- **Backup honesto**: com o espelho ligado, o resultado traz `aviso` de que
  o envio ao Neon não está disponível (dump apenas local); toggle na tela
  fica desabilitado com a mesma mensagem. `script_restauracao` devolve
  comando sem senha no argv + `PGPASSWORD` no ambiente.

### Validação (beta)

- Desktop: suítes afetadas verdes (tema/config/login/main/tour/conexão/
  tela principal/relatórios atualizados). Backend: unitários puros verdes
  localmente (migração, fail-closed, cooldown, mensagens); integração com
  banco (auth, sync, licenciamento, arte) roda no CI. Ruff/mypy verdes;
  validador do instalador OK (compilação ISCC).

## [0.6.23] - 2026-12-13 — Autostart do daemon no servidor, Home compacta, tema no menu do usuário e fim dos hex soltos

### Adicionado

- **Autostart do daemon (R09b)**: instalar/atualizar como **Servidor** cria a
  tarefa agendada `PrintGest Local API` (`ONSTART`, SYSTEM) que sobe o
  `PrintGestAPI.exe` no boot, antes de qualquer login — as estações não
  dependem de alguém abrir o desktop na máquina servidora. A tarefa é
  removida ao instalar como Estação e na desinstalação. Falha de
  `schtasks` é best-effort com log (o desktop continua subindo sob demanda).
- **Tema no menu do usuário**: submenu *Tema* (Automático/Claro/Escuro,
  exclusivo e sincronizado com o modo vigente) no chip do usuário na barra
  superior — todos os perfis alcançam, sem depender da tela admin de
  Configuração.
- **Termo de cor central** `cor_tema(token, legado)` em `ui/widgets.py`:
  desenho manual (marca do produto, skeletons, balão do tour, célula de
  desconto, grade de itens pendentes, placeholder de conexão/ativação,
  total da OS) lê a cor do tema vigente, com o hex legado só como fallback
  sem manager. Banner de atualização sem stylesheet inline com hex — fundo
  e borda vivem no `base.qss` por tokens (`$atencao_container`/`$atencao_borda`).

### Corrigido

- **Home compacta**: listas de pendências/entregas com altura dinâmica
  (32px por linha, máx. 5 com rolagem) em vez de mínimo fixo de 96/120px —
  um item só não empurra mais o Faturamento para baixo da dobra.

### Validação (beta)

- Desktop: 145 testes verdes nas áreas afetadas (tema/config/login/main/
  tour/conexão/atualização/tela principal, ordem da suíte); validador do
  instalador OK (compilação ISCC + asserções de tarefa/ACL); sintaxe do
  comando `schtasks` conferida até a checagem de permissão (esta sessão não
  é elevada; o instalador roda admin).

## [0.6.22] - 2026-12-13 — Correção: listas da Home ilegíveis no tema escuro

### Corrigido

- **Faixas "Caixa fechado…" e entregas preto-sobre-preto no escuro**:
  screenshot da homologação (0.6.21) mostrou as listas de pendências e de
  entregas com fundo quase preto e item em preto. Causa reproduzida
  offscreen: o item de `QListWidget` nasce com foreground preto do Fusion
  (o tema claro mascarava) e o viewport herdava o fundo `canvas`
  (#020617). Correção em duas camadas: regras explícitas de item-view no
  `base.qss` (fundo `$surface`, texto `$texto`, seleção `$primary`) e
  foreground explícito por item via token do tema (`texto` para itens
  comuns, `erro` para atrasadas — antes era o vermelho fixo `#dc2626`).
  Verificado por renderização offscreen: texto claro sobre fundo escuro
  (1.391 pixels de texto >180 de luminância antes invisíveis).

### Validação (beta)

- `test_theme`/`test_main`/`test_conexao_servidor` verdes (36 testes, ordem
  da suíte), incluindo regressão das regras de item-view no stylesheet e
  do `_cor_tema` com/sem manager.

## [0.6.21] - 2026-12-13 — Tema Claro/Escuro/Automático integrado (U1)

### Adicionado

- **Tema Claro, Escuro e Automático** (pacote `printgest_tema` integrado a
  `desktop/printgest/ui/tema/`): `ThemeManager` criado logo após o
  `QApplication` e **antes da primeira janela** — vale já para conexão,
  ativação e login; padrão Automático seguindo o tema do Windows em tempo
  real (Qt 6.8 no pacote); preferência por usuário do Windows/estação via
  `QSettings`; troca imediata sem reiniciar.
- **QSS portado para tokens**: o stylesheet atual (~680 linhas de
  `ui/theme.py`) virou `base.qss` tokenizado (`$nome`), com os valores
  claros **idênticos** aos atuais (aparência clara não muda; `primary_hover`
  claro escurecido para passar contraste 4,5:1 com `on_primary`) e o escuro
  derivado da paleta Slate do pacote — pares de texto/fundo ≥4,5:1 nos dois
  temas (teste de contraste mantido). Fontes resolvidas e assets SVG entram
  na substituição como antes. `base.qss` declarada nos `datas` do spec do
  PyInstaller (sem isso o exe quebrava na abertura).
- **Seletor em Configurações > Personalização > Aparência**: aplica na hora,
  não passa pelo Salvar da ficha nem pelo servidor (preferência local da
  estação); o balão do tour redesenha com as cores do tema vigente.
- **`temporary_light()`** no manager: força claro só no bloco
  (impressão/PDF, RF-UI-07) sem persistir nem mudar o modo configurado.

### Limitações conhecidas

- Alto contraste do Windows ainda não é tratado (aceite pendente do plano).
- Widgets que ainda usam `CORES`/hex literais fora do QSS (ex.: banner de
  atualização) seguem em cores claras — inventário de 15 ocorrências em
  `.py` para a migração seguinte. A cor primária do pacote de tema pode ser
  substituída pela oficial do Design System quando ela existir.

### Validação (beta)

- `test_theme` novo (contraste dos dois temas incl. tokens legados, modo
  automático seguindo o sistema, persistência, `temporary_light`,
  presença de tokens) + suítes de login/config/conexão/main/tour verdes
  (83 testes); smoke de boot offscreen (stylesheet sem placeholders,
  seção Aparência presente com o manager via propriedade do app).

## [0.6.20] - 2026-12-12 — Continuação da auditoria: chave TLS protegida, renovar com cooldown, docs fora de produção e sessão com teto/tenant

### Corrigido

- **Pasta `tls` com ACL restrita no instalador**: `servidor.key` (PEM sem
  criptografia) ficava legível por qualquer usuário local
  (`users-modify`); agora `RestringirPastaTls` aplica o mesmo `icacls /T`
  da pasta do PostgreSQL (SYSTEM/Admin/usuário instalador).
- **Cooldown no renovar manual da licença** (60s, configurável): o endpoint
  público devolve a situação atual sem bater no RedGest de novo — sem
  martelamento por qualquer chamador da LAN. O loop de fundo não é afetado.
- **`/docs`, `/redoc` e `/openapi.json` desligados fora de `dev`/`test`**:
  o schema completo da API não fica legível sem sessão numa instalação
  empacotada.
- **Token do link público de arte só em hash**: grava SHA-256 (como a
  sessão de usuário); o claro aparece uma única vez na resposta da criação.
  Links gerados antes desta versão ficam inválidos (nunca houve consumo
  público deles).
- **Sessão confere o tenant a cada requisição**: usuário/filial-empresa
  precisam pertencer ao inquilino hoje resolvido (gestor segue a regra do
  login único) — token de outra instalação sobre o mesmo banco, ou CNPJ
  trocado em runtime, não sustenta mais a sessão.
- **Teto absoluto de sessão** (`session_max_dias`, 30): o TTL deslizante não
  vira mais sessão eterna.
- **`trocar_senha` conta falhas**: senha atual errada incrementa o mesmo
  lockout do login (sessão roubada não testa a senha sem custo).

### Validação (beta)

- Unitários novos (cooldown, hash do link, bloqueio no trocar-senha,
  sessão/tenant) — integração com banco roda no CI; puros verdes
  localmente. Gate de docs verificado em processo real com
  `PRINTGEST_ENV=local` (rotas ausentes). Ruff/mypy verdes; validador do
  instalador OK (compilação ISCC + asserção da ACL `tls`).

## [0.6.19] - 2026-12-12 — Correções da reauditoria: cofre do PG, `.env` da migração, bloqueio no 1º acesso e backup congelado

### Corrigido

- **Fallback do cofre do PostgreSQL só persiste senha testada**: com o
  `postgres.dat` perdido, a senha da URL só é salva depois de um `SELECT 1`
  de prova bem-sucedido. Antes, a senha nominal do template era salva sem
  testar e o boot travava para sempre (o fallback era pulado nas subidas
  seguintes). Sem senha válida, a falha agora é a mensagem clara de cofre
  não encontrado.
- **Migração grava URL nominal no `.env`, in-place**: a senha SCRAM real
  nunca vai ao arquivo (o daemon a resolve do cofre em memória a cada
  subida); a escrita trunca o arquivo existente preservando a ACL restrita
  do instalador (sem temporário + replace) e remove a linha
  `PRINTGEST_NEON_URL_ORIGEM` se ela estiver gravada.
- **Bloqueio vale no primeiro acesso**: tentativas de código erradas contam
  para o lockout **e** o bloqueio é aplicado no fluxo (423 passa a valer
  também aí — antes as falhas contavam, mas nada pausava os chutes).
- **Backup local no executável congelado**: `_pg_bin()` usa a raiz
  frozen-aware do instalador (`{app}\postgres\pgsql\bin`) em vez do caminho
  `.dev` do repositório, que nunca existia no produto instalado; destino
  padrão explicita a pasta do instalador (`PrintGestAPI\.dev\backups`).
- **Re-whitelist no upload do sync**: `enviar_lote` filtra o payload de
  novo na subida — linhas legadas pré-whitelist (ou inseridas direto no
  banco) não levam campo fora da lista ao Neon consolidado.

### Validação (beta)

- Unitários novos (fallback de senha certo/errado sem persistir, `.env`
  in-place sem origem nem temporário, bloqueio no 1º acesso, re-filtro no
  upload) verdes onde não exigem banco; ruff check/format e mypy verdes
  (115 arquivos). Integração com banco roda no CI.

## [0.6.18] - 2026-12-12 — Inicialização offline: fim do 500 na janela stale e boot mais curto

### Corrigido

- **Erro de conexão com o banco vira 503, não 500**: handler específico de
  `OperationalError` derruba o flag de disponibilidade na hora e responde o
  envelope de banco indisponível. Fecha a janela stale em que
  `/v1/auth/me` (e qualquer rota autenticada) estourava 500 nos primeiros
  ~60s após a queda — keep-alive falho também derruba o flag imediatamente
  (callback registrado no `db.py`), e a primeira checagem do monitor de
  banco agora vem em ~10s (depois volta a 60s).
- **Monitor de banco fora do event loop**: `SELECT 1` e migrations/bootstrap
  de reconexão rodam via `asyncio.to_thread` — `/health` não congela mais
  durante as checagens.
- **Timeout de conexão nas migrations**: engine do Alembic com
  `connect_timeout=10` (parity com o engine da app) e `timeout=180` no
  subprocesso de dev — boot offline não espera mais o timeout do SO/driver.
- **Mensagem 503 dinâmica**: nomeia o destino real (host remoto ou
  "PostgreSQL embarcado") em vez do texto fixo "(Neon)" — nunca credencial.
- **Retry do modal de restauração revalida a sessão**: com token, "Tentar
  novamente" chama `/v1/auth/me` de novo (token pode ter expirado durante a
  queda) em vez de pular direto para a situação da licença; texto do modal
  ficou neutro (sessão ou licença).
- **Indicadores honestos e boot sem congelar**: a tela de login respeita o
  retorno de `testar_comunicacao` (degradado pinta offline, não "online");
  `_aguardar_daemon_pronto` bombeia `processEvents`; o `garantir` bombeia
  eventos antes de encerrar a porta antiga; o diálogo de subida do daemon
  pode ser cancelado (a abertura segue pelo fluxo normal).

### Validação (beta)

- Backend: testes novos (503 por erro de conexão derrubando o flag,
  mensagem dinâmica sem segredo, keep-alive derrubando o flag) — rodam no
  CI com banco; unitários puros verdes localmente. Desktop:
  `test_main`/`test_login`/`test_daemon`/`test_conexao_servidor` verdes
  (48 testes, ordem da suíte). Ruff check/format e mypy verdes (115
  arquivos).

## [0.6.17] - 2026-12-12 — P1: primeiro acesso com código de posse, consolidado endurecido e porta automática no Servidor

### Corrigido

- **Primeiro acesso com código de posse**: funcionário novo e admin de
  bootstrap nascem com código aleatório (só hash PBKDF2 + expiração de 7
  dias no banco). A gerência recebe o código uma única vez na criação
  (diálogo do cadastro) e o funcionário o informa no diálogo de primeiro
  acesso — saber o login não basta mais para assumir a conta. Sem código ou
  com código errado: 401 genérico contando como falha de login. Conta
  inativa não recebe sessão por aqui. Contas legadas sem código seguem o
  fluxo público antigo com aviso em log (não tranca instalação já
  provisionada). Código expirado se recupera limpando `codigo_*` da conta
  no banco pelo suporte (volta o fluxo legado) ou emitindo um novo hash.
- **Consolidado endurecido**: whitelist de campos por entidade no
  `registrar_evento` (segredo nenhum sai no payload; entidade desconhecida
  grava vazio e a API recusa a criação); `empresa_id` no insert quando a
  coluna existe no destino; leituras sobem com `set_config(app.filial_id)`;
  `sslmode` explícito diferente de `require`/`verify-full` é recusado no
  cadastro e na conexão; erro da descida de mestres expõe só o tipo da
  exceção. Script `consolidacao_neon.sql`: coluna `empresa_id` + `FORCE
  ROW LEVEL SECURITY` + instrução de role mínimo por filial (nunca owner).
- **Porta liberada automaticamente no modo Servidor**: escolher Servidor já
  liga a rede (`0.0.0.0:8765` + `rede.txt`, também na atualização
  silenciosa — sem depender de checkbox esquecido), e a regra de firewall
  é criada/verificada (`show rule`) em toda instalação/atualização de
  servidor, agora com `profile=any` + `remoteip=LocalSubnet` (a rede da
  gráfica costuma ser "Pública" no Windows e regra só-Privado não se
  aplicava; a contenção real é a origem ser só sub-rede local).

### Validação (beta)

- Unitários backend/desktop (código de posse, inativo, whitelist, TLS) e
  ruff/mypy verdes; validador do instalador OK (compilação ISCC + asserções
  de firewall/rede automática). Testes de integração com banco rodam no CI.
- E2E real em cluster local descartável: migrations até o novo head,
  funcionário criado com código, claim sem código/errado recusado, com
  código concluído e login liberado; conta inativa recusada mesmo com
  código certo.

## [0.6.16] - 2026-12-12 — P0 de segurança: tenant fail-closed e PG embarcado fechado

### Corrigido

- **Tenant fail-closed para banco remoto**: com `PRINTGEST_DATABASE_URL`
  apontando fora do loopback e sem CNPJ resolvido (`.env` → cofre local), o
  daemon **não sobe** e login/primeiro-acesso/sessões são recusados com o 401
  genérico. Acaba o modo legado que buscava o login global no Neon
  compartilhado (autenticava usuário de qualquer gráfica e resolvia
  homônimos para a demo). `dev`/`test` e banco loopback não são afetados.
  ⚠️ Antes de atualizar um servidor ainda no Neon: preencha o CNPJ no wizard
  (modo Servidor) ou confirme `licenca.dat` do cofre no perfil do daemon —
  sem tenant resolvido a API não inicia (mensagem no `printgest-api.log`).
- **PostgreSQL embarcado fechado**: cluster novo nasce com SCRAM-SHA-256 e
  senha aleatória por instalação (cofre DPAPI local `postgres.dat`); cluster
  legado em `trust` é migrado na primeira subida (ALTER ROLE + pg_hba +
  reload). Nada de conexão local sem senha. A pasta `postgres\` do instalador
  (dados, logs, dumps de segurança) passa a ter ACL restrita a
  SYSTEM/Administradores/usuário instalador (`icacls /T`), em vez de
  `users-modify`.
- **Template do pacote sem a api_key do RedGest**: `empacotar.ps1` exclui
  `PRINTGEST_REDGEST_API_KEY` do `config-servidor.txt` embutido no Setup
  (qualquer portador do instalador extraía a chave). Contrato C passa a ser
  provisionado por instalação após o install, pelo suporte.
- Senha de banco fora de argv: `pg_dump` do backup local, `psql`/`pg_restore`
  da migração Neon→local e do `_garantir_banco` recebem a credencial por
  `PGPASSWORD` no ambiente, nunca na linha de comando do processo.

### Validação (beta)

- Unitários novos/atualizados (fail-closed, initdb SCRAM+pwfile, upgrade de
  cluster trust, fluxo da migração) verdes; ruff check/format e mypy verdes
  (115 arquivos); validador do instalador OK (inclui compilação ISCC e
  asserções de ACL/template).
- E2E reais: upgrade de cluster `trust` de dev (ALTER+pg_hba+reload, conexão
  sem senha recusada) e cluster novo via `--pwfile` em pasta temporária
  (banco criado e acessível só com a senha do cofre).

## [0.6.15] - 2026-12-12 — Migração assistida Neon → PostgreSQL embarcado

### Verificado

- **Não existe sincronização Neon → PG embarcado**: os usuários do cliente
  estão em `public.usuario` no Neon operacional (verificado por tenant/filial,
  com hash), mas o Sync Agent só **envia** o outbox local para o banco
  consolidado (`consolidado.evento_sync`, projeto separado), a descida cobre
  apenas mestres/resoluções e o PostgreSQL embarcado só nasce vazio
  (initdb + migrations + bootstrap). Numa reinstalação limpa, por isso, o
  login não era reconhecido no banco local.
- O `pg_dump` embarcado (PostgreSQL 16) **não** despeja o Neon operacional
  (PostgreSQL 18): `abortando por incompatibilidade de versão` — a migração
  usa cópia via `COPY`/psycopg, independente de versão.

### Adicionado

- **Migração assistida explícita de suporte**
  (`PrintGestAPI.exe --migrar-neon-para-local --confirmar-recriar --cnpj=<14>`):
  recusa com a API no ar, faz dump de segurança do banco local atual, recria
  o banco, cria o schema pelas migrations, copia as tabelas do Neon
  (coluna a coluna, leitura na origem), reajusta as sequências, verifica
  empresa/usuários do tenant e só então reescreve o `.env` para o banco
  local — falha na cópia volta ao dump de segurança. Nenhuma credencial do
  Neon viaja no instalador: a URL vem do ambiente do processo ou do `.env`
  vigente não-loopback. Ver `docs/backup_restore.md`.

### Validação (beta)

- Testes unitários da migração (recusas, ordem segura, rollback) verdes;
  ruff check/format e mypy verdes (114 arquivos). E2E real em banco local
  descartável contra o Neon operacional: 57 tabelas / 227 linhas copiadas e
  tenant conferido com usuário e hash no destino.

## [0.6.14] - 2026-12-12 — Reinstalação: CNPJ no wizard do servidor e diagnóstico de tenant/banco

### Corrigido

- **Login não reconhecido após desinstalar/reinstalar**: usuário e senha vivem
  no banco e o login é escopado pelo inquilino (`PRINTGEST_EMPRESA_CNPJ` →
  cofre local → legado/demo) em `tenants.usuario_por_login`. Numa instalação
  limpa o `.env` novo nascia sem o CNPJ do cliente (o campo não existia no
  wizard) — e, desde a 0.6.10, apontando para o PostgreSQL local vazio, onde
  só existe o `admin` de fábrica do bootstrap. O wizard do servidor agora
  pede o **CNPJ da empresa** (só no modo Servidor, validado no formato antes
  de avançar) e grava `PRINTGEST_EMPRESA_CNPJ` no `.env` quando preenchido;
  vazio preserva o `.env` existente (atualização) e o fallback do backend.

### Adicionado

- **Tenant/banco na tela de Diagnóstico**: o bloco `servidor` do diagnóstico
  passou a exibir `empresa_cnpj` (inquilino resolvido desta instalação) e
  `banco_host` (só o host da URL do banco, sem credencial) — no backend
  (`ServidorDiagnosticoOut`), na tela e no texto copiado. É o que distingue
  na hora "banco novo/vazio" de "inquilino errado" no suporte.

### Limitação conhecida

- Esta versão **não** recupera usuários de um banco já perdido/recriado: se a
  reinstalação partiu de uma pasta apagada ou de uma máquina nova, os dados
  continuam no banco anterior (Neon ou PG antigo) e a migração
  Neon→PG local segue sendo um passo explícito separado. No banco novo, o
  caminho de entrada é o `admin` em primeiro acesso.

### Validação (beta)

- Validador do instalador OK (compilação do `[Code]` no ISCC + asserções do
  campo CNPJ); desktop `test_rede`/`test_plataforma` verdes com tenant/banco
  na tela e na cópia; backend ruff check/format e mypy verdes (113 arquivos)
  e teste novo do diagnóstico cobrindo `empresa_cnpj`/`banco_host` sem segredo.

## [0.6.13] - 2026-12-11 — .env com acesso restrito e versão na tela de Diagnóstico

### Corrigido

- **`.env` exposto na pasta de instalação**: em Program Files o arquivo era
  legível por qualquer usuário local. O instalador agora restringe a ACL
  (`icacls /inheritance:r`, SYSTEM + Administradores + usuário instalador)
  nos `.env` do servidor e da estação após a escrita/migração — outros
  usuários da máquina não leem a URL do banco nem credenciais RedGest.
  Falha de ACL é best-effort (loga e segue).

### Adicionado

- **Versão do binário na tela de Diagnóstico**: a seção de conexão passou a
  exibir `Versão do binário (desktop)` (e no texto copiado), além da versão
  do servidor já existente — divergência estação×servidor fica visível de
  imediato no suporte.

### Validação (beta)

- Validador do instalador OK (compilação do `[Code]` no ISCC + asserções de
  ACL); `test_plataforma` verde com a versão do binário na tela e na cópia.

## [0.6.12] - 2026-12-11 — Daemon se recupera ao voltar a rede (beta)

### Corrigido

- **Queda de rede com o daemon já no ar**: o modo degradado só era avaliado
  no startup; quem subia online seguia com `/health` 200 e cada requisição
  esperando timeout de conexão ao ficar offline — e, ao voltar a rede, o
  estado não se recalibrava. Agora `_loop_banco` monitora o banco a cada
  60 s nos dois sentidos (degrada e recupera sozinho, rodando
  migrations/bootstrap só na transição de volta).
- **Sonda do daemon mais paciente** (`timeout=3.0` na primeira checagem do
  `garantir`) para não matar um daemon saudável sob carga.
- **Instalador encerra o daemon com até 3 tentativas** (antes: uma) antes de
  prosseguir/abortar — dispensa o "matar na mão" pelo Gerenciador de Tarefas
  quando o watchdog ressuscita o processo entre o encerramento do desktop
  e o da API.

### Validação (beta)

- Backend: ruff check/format e mypy verdes (113 arquivos); teste do monitor
  de banco (`_checar_banco`) verde. Desktop: `test_daemon` verde (13).

## [0.6.11] - 2026-12-11 — Upgrade força Program Files (beta)

### Corrigido

- **Upgrade podia reaproveitar o diretório antigo em AppData**: sem
  `UsePreviousAppDir=no`, o Inno Setup detecta a instalação anterior
  por-usuário e mantém seu `AppDir` apesar do novo `DefaultDirName` em
  Program Files — a máquina seguia executando o binário antigo. Agora o
  upgrade instala sempre em `{pf}\PrintGest` (x64), migrando `.env` e
  certificado/PIN da pasta antiga em AppData (comportamento da 0.6.6).

### Validação (beta)

- Validador do instalador OK (compilação do `[Code]` no ISCC + asserção
  `UsePreviousAppDir=no`).

## [0.6.10] - 2026-12-11 — PostgreSQL local operacional (PDV offline)

### Corrigido (premissa do sistema)

- **PostgreSQL local volta a ser o banco operacional** (correção de premissa
  que supersede o waiver "Neon operacional"): o instalador do servidor volta a
  embarcar o PostgreSQL (`{app}\postgres`, loopback, `initdb` na primeira
  subida) e instalações **novas** nascem com
  `PRINTGEST_PG_EMBARCADO=true` + URL loopback — PDV/caixa/login operam sem
  internet; o Neon fica para backup/consolidação (Sync Agent com backoff já
  existente) e a licença tem a tolerância offline do RedGest.
- **Instalações existentes não são trocadas silenciosamente**: o instalador
  preserva o `.env` atual (quem está no Neon continua no Neon até a migração
  de dados ser executada de forma explícita — trocar a URL sem migrar os
  dados esvaziaria a operação). O diretório `postgres\data` nunca é apagado
  pela desinstalação.

### Validação (beta)

- Build do instalador com a árvore `pgsql` embarcada; validador do instalador
  OK (URLs/ACLs/migração e asserções do PostgreSQL embarcado).

## [0.6.9] - 2026-12-11 — Divergência HTTP×HTTPS nos dois sentidos (beta)

### Corrigido

- **Cliente HTTP puro contra servidor HTTPS** (`Server disconnected without
  sending a response`): a frase passa a ser reconhecida como divergência de
  protocolo (antes caía no fallback TCP da sonda e parecia "daemon saudável",
  estourando depois como traceback opaco no validar sessão). A sonda não usa
  mais fallback TCP para `RemoteProtocolError`; telas mostram a mensagem
  acionável de atualizar estação/servidor para a mesma versão.

### Validação (beta)

- Desktop: `test_daemon`/`test_tls_cliente`/`test_conexao*` verdes
  (45 focados), incluindo o caso da desconexão sem resposta.

## [0.6.8] - 2026-12-11 — Protocolo TLS desencontrado (diagnóstico e correção)

### Corrigido

- **Estação TLS contra daemon HTTP** (`[SSL: WRONG_VERSION_NUMBER]`, com
  `Invalid HTTP request` no log do servidor): versões desencontradas
  estação/servidor agora são **detectadas como protocolo divergente** — a
  sonda do daemon não cai mais no fallback TCP que mascarava o problema, o
  `garantir` encerra o processo antigo na porta antes de subir o empacotado,
  e as telas mostram mensagem acionável (“atualize servidor e estação para a
  mesma versão”) em vez do erro cru do OpenSSL ou da falsa pista de
  certificado/PIN.
- **Health degradado offline**: `/health` 503 `degraded` + `/v1/*` 503
  imediato enquanto o banco (Neon) estiver indisponível, com retry de
  migrations/bootstrap a cada 60 s em background (o daemon não morre mais
  no startup sem internet).

### Validação (beta)

- Desktop: `test_daemon`, `test_tls_cliente` e `test_conexao` verdes
  (probe de protocolo, encerramento na porta, mensagem na tela de conexão).
- Backend: compilação/import OK; teste de health degradado adicionado
  (exige PostgreSQL local, indisponível neste ambiente).

## [0.6.7] - 2026-12-10 — OS × Projetos integrados e Relatórios funcionais (beta)

### Adicionado

- **Relatórios de verdade** (a tela era placeholder): Vendas por Período
  (série do dashboard, 7/30 dias), Clientes que Mais Compram, Serviços Mais
  Executados e Aniversariantes do Mês — novos endpoints
  `/v1/relatorios/*` (gerente+), com seletor de período/mês e resumo.
- **RN2 — cartão espelhado da OS**: criar/atualizar/mudar status/converter/
  cancelar a OS reflete no cartão vinculado (lista por `status_os`, título com
  número/cliente, arquivo ao cancelar), com a ficha exibindo o vínculo.

### Corrigido

- **Responsável/membros do Kanban** voltam a funcionar para gerente/operador:
  novo `GET /v1/projetos/usuarios` (operador+) em vez do admin-only
  `/v1/usuarios`, que devolvia 403 e deixava os combos vazios.
- **OS entregue/cancelada/convertida abre somente leitura** na tela (antes o
  formulário aceitava digitar e só o backend rejeitava no salvar).

### UI sobre APIs existentes

- Cartão rico em abas: etiquetas, checklists (concluir/excluir itens),
  comentários e atividade.
- OS: ações Repetir pedido, Criar refação e Terceirizado do item
  (receber/conferir); diálogo de cotações via métodos públicos da Api.

### Validação (beta)

- Desktop: **710 passed, 4 xfailed** (suíte completa).
- Backend: testes novos de usuários do quadro, RN2 e relatórios; suíte com
  banco não roda neste ambiente (PostgreSQL local indisponível).

## [0.6.6] - 2026-12-10 — Instalador em Program Files e daemon offline (beta)

### Corrigido

- **Instalador do servidor não instala mais em AppData**: `DefaultDirName`
  passou para `{pf}\PrintGest` (x64), `PrivilegesRequired=admin`, com
  `[Dirs]` `users-modify` nos diretórios de dados mutáveis (logs, TLS,
  backups). O `.env` e o certificado/PIN da instalação antiga em
  `%LOCALAPPDATA%\Programs\PrintGest` são **migrados** automaticamente
  (nunca sobrescreve um `.env` novo), preservando tenant e PIN das estações.
- **Daemon não morre mais offline**: se migrations/bootstrap falharem no
  startup (Neon inalcançável), o Local API Service sobe em modo degradado —
  `/health` responde 503 `degraded`, `/v1/*` é barrado com 503 imediato e um
  loop retenta a cada 60 s até reconectar, sem reiniciar o processo. A sonda
  do desktop trata o degradado como "processo vivo" (sem ressuscitar daemon).

### Validação (beta)

- Desktop: `test_daemon` verde (probe degradado); instalador validado com
  compilação do `[Code]` no ISCC (Program Files, ACLs, migração AppData).
- Backend: teste de health degradado adicionado; suíte com banco não roda
  neste ambiente (PostgreSQL local indisponível).

## [0.6.5] - 2026-12-10 — TLS do servidor empacotado e 500 ao salvar O.S. (beta)

### Corrigido

- **Servidor empacotado subia em HTTP, não HTTPS**: o instalador/template
  gravam `PRINTGEST_TLS=true`, mas o campo do backend era `tls_habilitado`
  (env `PRINTGEST_TLS_HABILITADO`) e nunca ligava — estações com TLS
  configurado falhariam contra um daemon HTTP. O campo passou a `tls`
  (env `PRINTGEST_TLS`, com propriedade `tls_habilitado` compatível). O
  instalador agora grava também TLS/cert/pin no `.env` do desktop da própria
  máquina servidora, para o loopback falar HTTPS com o certificado local.
- **`PUT /v1/os/{id}` retornava 500** (`UniqueViolation` em
  `ordem_servico_item (ordem_servico_id, seq)`) ao trocar o item por um novo
  sem `id`: `_mesclar_itens` reenumerava os `seq` para negativos só em
  memória, e o UnitOfWork inseria o item novo antes de atualizar/apagar os
  antigos. Agora dá `flush()` após negativar, liberando os `seq` no banco
  antes de qualquer INSERT. Regressão coberta por
  `test_atualizar_troca_item_por_item_novo_sem_id`.

### Validação (beta)

- Backend: `test_tls_local` verde (inclui a env `PRINTGEST_TLS`); o teste da
  O.S. exige PostgreSQL local (indisponível neste ambiente).
- Instalador: `validar_regra_instalador.ps1` OK com compilação do `[Code]`.

## [0.6.4] - 2026-12-09 — Diagnóstico de conexão e padrão IPv4 (beta)

### Adicionado

- **Diagnóstico de conexão** na tela Diagnóstico: modo da instalação, hostname
  e IPs deste computador, endereço configurado, e da máquina do servidor —
  hostname, IP, porta, bind, versão e TLS (pin truncado). Tudo incluído no
  texto de **Copiar diagnóstico**, sem segredos. Backend expõe o bloco
  `servidor` no diagnóstico (`diagnostico_service`), com schema dedicado.

### Corrigido

- **Padrão IPv4 (D-LAN-01):** `ips_da_rede` (desktop) e `ip_lan` (backend)
  passam a aceitar somente IPv4 unicast roteável, rejeitando loopback,
  APIPA/link-local (`169.254.*`), multicast, reservados e `0.0.0.0`.
  A tela de conexão rejeita `0.0.0.0` e literais IPv6 com mensagem acionável.
  Porta do rodapé extraída via `urlparse` (`porta_de_url`), sem `rsplit`.
- **Rótulos de endereço dinâmicos:** login, modo leitura e o aviso de daemon
  indisponível mostram `api.base_url_display` em vez de `127.0.0.1:8765` fixo.

### Validação (beta)

- Desktop: **677 passed, 4 xfailed**; focados de rede/IP/diagnóstico verdes.
- Backend: `test_tls_local` verde (inclui filtro IPv4); suíte com banco exige
  PostgreSQL local (indisponível neste ambiente) — teste
  `test_diagnostico_servidor` adicionado para o CI local.

## [0.6.3] - 2026-12-09 — Firewall pede elevação no instalador (beta)

### Corrigido

- **Instalação do servidor não criava a regra de firewall**: o setup roda com
  privilégio mínimo e o `netsh` exige Administrador, então a instalação
  mostrava o comando manual. Agora `GarantirRegraFirewall` tenta sem elevação
  e, se falhar, pede o **UAC uma vez** (`ShellExec 'runas'` num único `cmd`
  que apaga e recria a regra `PrintGest Local API`). Recusar o UAC mantém o
  comando assistido; em `/VERYSILENT` nenhum prompt é mostrado e a regra
  existente é preservada.

### Validação (beta)

- `validar_regra_instalador.ps1` OK, incluindo a compilação do `[Code]` no
  ISCC e as novas asserções de elevação/silencioso.

## [0.6.2] - 2026-12-09 — Cruzamento Usuários × Funcionários (beta)

### Corrigido

- **Sincronização nome/e-mail:** editar nome ou e-mail em Funcionários espelha
  na conta de login, e editar em Usuários espelha no funcionário — mesma
  transação, tolerando FKs legadas divergentes nos dois sentidos.
- **Ciclo de vida único:** desativar/excluir funcionário desativa a conta
  vinculada e encerra sessões; desativar/excluir usuário desativa o
  funcionário. Reativar por qualquer uma das telas reativa o par.
- **Exibição de vínculo/estado:** Usuários mostra funcionário vinculado,
  1º acesso pendente e bloqueio vigente (com data), além do botão
  **Desbloquear**; Funcionários mostra login, nível e 1º acesso.
- **Busca de funcionários corrigida:** a lista filtra por nome/cargo/CPF e
  aceita `ativo=true|false|all` (a tela ganhou filtros Ativos/Todos/Inativos);
  sem o parâmetro, os combos operacionais seguem vendo só ativos.
- **Criação de conta:** `POST /v1/funcionarios` (que cria o login) passou a
  exigir GERENTE+; operador mantém consulta/edição dos cadastros existentes.

### Validação (beta)

- Desktop: **676 passed, 4 xfailed**; focados de usuários/funcionários verdes.
- Backend: testes novos de sincronização/ciclo/busca/permissão adicionados,
  mas a suíte exige PostgreSQL local (indisponível neste ambiente);
  `py_compile` e import de `app.main` OK.

> A seção **[0.6.1]** abaixo é a release anterior; esta versão carrega as
> correções do cruzamento Usuários × Funcionários sobre a mesma base.

## [0.6.1] - 2026-12-08 — Fallback de filial, atualização segura, LAN/TLS e CI verde (beta)

### Adicionado (beta 08/12/2026)

- **TLS na LAN (D-LAN-02, Opção A):** o servidor gera certificado autoassinado por instalação (SAN com hostname, IP LAN e loopback) e o instalador distribui certificado + PIN às estações. Cliente valida certificado e PIN de forma fail-closed — sem `verify=False`. `-Tipo beta` no manifesto `latest.json` suprime a notificação de atualização no desktop.
- **Porta padrão 8765** (D-LAN-01) no backend, cliente, sonda do daemon e instalador.
- **Regra de firewall privada** `PrintGest Local API` (TCP 8765, `LocalSubnet`, idempotente, removida na desinstalação); falha exibe comando assistido.
- **Registro de estação no login** com UUID local estável (F02) e precedência do `.env` do instalador sobre `QSettings` antigo (F04).

### Corrigido (beta 08/12/2026)

- **Token de sessão em claro no disco** (R10): payload cifrado com DPAPI no Windows + migração automática do formato legado.
- **Análise PRD v3.4 × código** com decisões registradas: Neon mantido como operacional (waiver), portas, TLS, fiscal/módulos adiados, sincronização direct-to-Neon e CNPJs distintos da mesma raiz.

### Validação (beta)

- Backend: teste de provisionamento TLS **1 passed**; suíte completa exige PostgreSQL local (não disponível neste ambiente).
- Desktop: **675 passed, 4 xfailed**; validador do instalador **OK** (com compilação do `[Code]` no ISCC).

### Corrigido

- **Atualização do instalador não abortava quando o processo antigo não
  morria**: o `taskkill` era executado, o código de saída era registrado no log
  e a instalação **prosseguia** — sobrescrevendo binários ainda em uso. O
  novo `PrintGestAPI.exe` subia com *Address already in use* e a máquina
  ficava **sem API** depois da atualização. Agora `EncerrarProcesso` e
  `AguardarPortaLiberada` devolvem sucesso/falha e o `PrepareToInstall`
  **cancela a instalação** com uma mensagem clara ao usuário.
  - O **desktop é encerrado antes da API**: enquanto ele estiver vivo, o
    watchdog interno (a cada 30 s) reanimaria o daemon recém-encerrado e a
    porta voltaria a ficar ocupada.
  - A porta vem de `PRINTGEST_API_PORT` do `.env` (padrão 8000), detectada com
    `netstat -ano` + `LISTENING`.
- **LEIA-ME do instalador contradizia o pacote**: o manual anunciava sempre a
  senha de fábrica `admin123`, mas o template embutido exige **primeiro
  acesso** (o admin nasce sem senha). O texto agora é **derivado do template
  realmente empacotado** (`PRINTGEST_ADMIN_INICIAL_PRIMEIRO_ACESSO`), então
  o usuário final sempre recebe a instrução correta.
- **`primeira_filial()` devolvia uma `Row` do SQLAlchemy, não um `int`**: a
  query de uma coluna com `.first()` devolve `(1,)` em vez de `1`. O valor
  ia parar como `filial_id` de gravação (`filial_de_gravacao`) e de consulta
  (`filial_efetiva`), e como lista de ids em `projetos_service` — estourando
  no bind do parâmetro. Agora usa `.scalar()` com `LIMIT 1` (`scalar()` sem
  `LIMIT` levantaria `MultipleResultsFound` num banco com várias filiais).
  O teste antigo comparava `Row` com `Row` — tautologia que não pegava nada;
  agora exige `int` de verdade e prova que o valor serve como parâmetro.
- **Checagem de tag não pode reprovar o push depois do release**: o validador
  exigia que a tag `v<versão>` apontasse para o HEAD em **toda** checagem.
  Depois de publicar a `v0.6.0` o `main` continua recebendo commits — a tag
  é antiga por definição. A exigência virou a flag `--exigir-head`, usada só
  no job de release.
- **Teste do cofre passou a ser Windows-only**: `test_cofre_unitario.py::
  test_proteger_texto_simples` assumia DPAPI sem o guard que o teste irmão
  já tinha — no Linux (CI) o cofre devolve o texto em claro e o teste
  falhava. Já falhava antes desta série de commits.

### Ferramentas

- **Validador do instalador com checks de regressão (R09/R02b)**:
  `scripts/validar_regra_instalador.ps1` passa a falhar se o *abort* da
  atualização sumir, se a ordem desktop→API for invertida, se o LEIA-ME
  deixar de acompanhar o template e se o bloco `[Code]` **não compilar**
  (quando o Inno Setup 6 está na máquina). O comando roda no CI (job
  **Build Installers**).
  - O validador já estava **vermelho no `main`** por um falso positivo
    (o padrão do manifesto não aceitava o sufixo do instalador único) —
    corrigido.
- **CI de tipagem (mypy) verde**: 6 avisos de imprecisão de tipo em 5
  módulos. Nenhum era bug de runtime — o código já checava o `None` em
  runtime, o mypy só não conseguia correlacionar os ramos. Corrigidos com
  anotações de tipo, narrowing explícito e um `type: ignore` para a
  limitação conhecida do mypy com `@computed_field` sobre `@property`.
  Com isso, os quatro jobs do CI (`ruff lint`, `ruff format`, `mypy` e
  `pytest`) passam.

### Dados

- **Passo 3 da migração de reparenting executado no Neon** (2026-12-06, com
  autorização explícita e branch de backup `br-sparkling-butterfly-b5slyfcx`):
  as 4 vendas avulsas com vínculo de cliente foram movidas para a filial de
  destino (7 e 8 → Kurosaki; 6 e 12 → Gráfica 3), o item 13 deixou de
  apontar para um produto da Demo (descrição preservada) e os admins
  inalcançáveis da Demo (ids 3 e 4) foram **desativados** — sem excluir, o
  que preserva o histórico das caixas. Registro completo em
  `scripts/migracao_reparenting_tenant.sql`.

### Validação

Backend: **772 passed, 5 skipped** (CI, Linux) · **775 passed, 2 skipped**
(Windows — os 3 skips extras são do cofre com DPAPI, que exige Windows).
`ruff check .`, `ruff format --check .` e `mypy app --ignore-missing-imports`
limpos. `scripts/validar_versao.py` ok.
`scripts/validar_regra_instalador.ps1` verde (inclui a compilação do
`[Code]` pelo ISCC 6.7.3). CI com **3/3 jobs verdes**.

---

## [0.6.0] - 2026-12-05 — Product Tour (F0) e versionamento SemVer

### Adicionado

- **Tutorial do PrintGest (F0 do Product Tour)**: balão flutuante passo a
  passo que destaca **botões reais** da tela (não uma cópia). O anel de luz
  é transparente para o mouse — o clique atravessa e chega ao botão de
  verdade. Disponível em **menu do usuário → "Tutorial do PrintGest"**;
  `Esc` encerra.
  - Motor em três camadas: `desktop/printgest/ui/tour/ancoras.py` (âncoras),
    `baloes.py` (anel + balão) e `controlador.py` (máquina de passos).
  - Âncoras pela propriedade dinâmica `tourId` — não pelo `objectName`
    (token de QSS) nem pelo texto (literal, sem i18n).
  - Balão em janela top-level `Qt.Tool` + `WA_ShowWithoutActivating`: flutua
    acima de diálogos modais sem roubar o foco do app.
  - Seta desenhada no balão, com a ponta sobre o centro do alvo; sombra
    difusa para o cartão não "grudar" no fundo.
  - Alvo ausente → o passo é **pulado** após 4 s (o tutorial não trava).
  - Conteúdo **hardcoded** no F0 (a fase F1 troca por JSON declarativo — o
    motor já aceita sem reescrita).
- **Documentação do versionamento** (`docs/versionamento.md`): política
  SemVer (MAIOR/MENOR/CORRECAO), comportamento antes do `1.0.0`,
  pré-releases, onde a versão mora e checklist de release.
- **`shared/versao.py`**: implementação única da regra SemVer, compartilhada
  entre desktop, backend e scripts (mesmo padrão de `shared/cnpj.py`).
- **`scripts/validar_versao.py`**: confere que as 4 fontes de versão
  (desktop, backend, instalador e CHANGELOG) dizem a mesma coisa, que ela é
  SemVer válido, que a tag `v<versão>` existe e aponta para o `HEAD` e que
  **nenhuma outra tag representa a mesma versão**.
- **CI de versionamento** (`.github/workflows/versao.yml`): roda o validador
  a cada push/PR e a cada push de tag `v*`.

### Corrigido

- **`NameError` no fallback de filial global**: o aviso "fallback global com
  N empresas" usava `global _FALLBACK_AVISADO` sem a variável existir no
  módulo. Em qualquer banco com **mais de uma empresa** (exatamente o Neon
  compartilhado) a leitura levantava `NameError` e derrubava
  `tenants.primeira_filial()` — o caminho usado quando o CNPJ do inquilino
  não está configurado. Agora a flag é definida no módulo e há suíte própria
  para `app/services/tenants.py` (que não existia).
- **Regra da tag**: a tag do GitHub passa a ser **exatamente** `v` + a versão
  do app (`0.6.0` → `v0.6.0`). O histórico tinha `v0.5.58`/`v0.5.59`/
  `v0.5.60` para o app `0.5.57` — a colisão está encerrada e o validador
  impede que volte.

### Corrigido — conexão Servidor ↔ Estação

Saídas de uma varredura do processo de conexão (fluxo, endpoints, chamadas de
API e liberação de porta). Correções de baixo risco, todas com teste:

- **Agendamento respondia 401 em todas as chamadas** (alta): o CRUD do
  cliente (`desktop/printgest/core/api.py`) não mandava
  `Authorization: Bearer`, e o router do backend exige
  `require_nivel(OPERADOR)`. Listar funcionava (passa pelo
  `listar_com_filtros`); criar, obter, atualizar, concluir e remover não.
- **Estação travava 10 s ao abrir** (média): a espera do daemon local
  (`127.0.0.1:8000`) rodava também na estação, onde o backend fica na
  máquina servidora. Agora a espera é pulada no modo estação.
- **Logout congelava a janela** (média): `POST /v1/auth/logout` (timeout de
  12 s) rodava na thread da UI. A revogação foi para background, com o
  token capturado — um login novo não é revogado por engano.
- **`PRINTGEST_API_PORT` não chegava ao cliente** (média): o desktop sondava
  a porta 8000 fixa mesmo com o daemon escutando em outra porta (sintoma:
  "daemon não sobe" com o processo no ar). A porta agora é lida do ambiente
  na hora de criar o cliente e no probe de saúde.
- **Instalador não conferia o `taskkill`** (alta): o código de saída era
  capturado e nunca verificado; uma falha de permissão passava
  despercebida e os binários em uso eram sobrescritos. O instalador agora
  registra o código no log e **espera a porta do daemon ser liberada** antes
  de trocar os arquivos (evita `Address already in use`).
- **API exposta na rede em desenvolvimento** (alta): o `0.0.0.0` implícito
  (ausência da variável no `os.environ`) valia também em dev, onde o `.env`
  não é carregado nesse dicionário. O binding agora é **fail-closed**:
  `0.0.0.0` só com `PRINTGEST_API_HOST=0.0.0.0` configurado explicitamente
  (é o que o instalador grava quando a opção "servidor atende estações na
  rede" está marcada).

### Ferramentas

- **CI de lint/format verde de novo**: o `ruff` mais novo acusava 82 problemas
  em arquivos de teste do backend (regras novas + formatação) — o job de CI
  estava vermelho desde a última atualização do ruff. Corrigido (80 automáticos
  + 2 manuales) sem mudança de comportamento.

### Mudado

- **5 melhorias de UI/UX** (vindas da seção "Não publicado"):
  1. **Abas de Configurações**: de 3 fileiras (4+4+2, com linha órfã) para
     **2 fileiras de 5** com largura igual.
  2. **Card de parâmetros compacto**: 4 campos numa única linha, botões
     próximos e resumo vivo dos critérios no lugar do espaço vazio.
  3. **Defaults explícitos**: `Critério=Todos os produtos`,
     `Tipo=Percentual (%)`, placeholder do Valor coerente e categoria com
     item "Selecionar a categoria" (antes aparecia vazio/desabilitado sem
     explicação).
  4. **Badge AUDITADO com tooltip** explicando senha obrigatória + trilha
     de auditoria.
  5. **Trilha em tabela densa** com Data, **Usuário**, Critério, Tipo, Valor
     e Itens; o backend passa a devolver `usuario_nome`.

### Validação

Backend: **774 passed**. Desktop: **661 passed, 4 xfailed**. `ruff check .` e
`ruff format --check .` limpos em `backend/`. `scripts/validar_versao.py` ok.
O `[Code]` do instalador compila no Inno Setup 6 (`ISCC`).

Testes novos nesta versão: 9 do inquilino (`test_tenants.py`), 32 do
versionamento (`test_versionamento.py`), 17 do Product Tour (`test_tour.py`),
15 da conexão Servidor ↔ Estação (`test_conexao_servidor.py`,
`test_run_server_host.py` e o teste de logout em `test_tela_principal.py`).

---

## [0.5.57] - 2026-12-03 — Isolamento por inquilino (multi-tenant) corrigido

### Correção

- **Clientes da matriz sumiam / vazavam entre gráficas**: o filtro de cadastros
  só valia `filial_id` quando o usuário tinha filial. O usuário da **matriz**
  (`filial_id` NULO) ficava **sem filtro** (via todas as empresas do banco
  Neon compartilhado) e a comparação `filial_id == NULL` nunca casava (dados
  vazios). Agora a matriz/gestor enxerga **todas as filiais do seu próprio
  inquilino** — e **nunca** as de outra empresa.
- **Escopo aplicado a todo o sistema**: O.S./orçamentos, vendas de balcão,
  dashboard, estoque/kardex, financeiro, fiscal, precificação, produção,
  projetos (Kanban), arte, agenda, backup, transferências e cadastros
  auxiliares.
- **Escrita na matriz**: registro criado pelo gestor passa a ser gravado na
  filial **MATRIZ do seu inquilino** (antes podia ficar com filial NULA ou
  cair na filial de outra empresa).
- **Saldo de estoque do gestor**: o saldo lido e o alterado passam a ser o
  mesmo (antes divergiam — o kardex não batia com o saldo).
- **Registros derivados seguem o documento de origem** (arte, fiscal, consumo,
  terceirizado, variação, título a receber, link público).
- **Transferência de estoque**: destino precisa ser filial da **mesma
  empresa**; o gestor consegue confirmar/cancelar as transferências do seu
  inquilino (antes levava 403).
- **Login e gestão de usuários fail-closed** quando o inquilino configurado
  não tem filiais (antes caíam em busca global — vazamento).
- **Estorno de venda pelo gestor**: volta para a filial da venda (antes
  creditava a matriz e deixava a filial vendedora sem o estoque devolvido).
- **Gestão de usuários em multi-tenant**: entra o gestor **autenticado** (e
  só ele) — antes os gestores eram contados no banco inteiro e o do próprio
  inquilino sumia da lista.
- **Modo legado (sem CNPJ)**: o gestor volta a gerar variações e a usar o
  Kanban (antes recebia 404).
- **Consumo de produção** na filial da O.S. (antes a previsão ia para a
  matriz e a baixa saía na filial da O.S. — dois registros do mesmo documento
  em filiais diferentes).
- **Caixa da venda** na filial da venda (antes o gestor podia vender na
  matriz e lançar o dinheiro no caixa de uma filial irmã).
- **Fallback de filial global** avisa no log quando o banco tem mais de uma
  empresa (o fallback só é seguro em base mono-empresa).
- **Gestão de usuários pelo gestor**: cria na matriz, administra a própria
  conta e desativa usuários das filiais do seu inquilino (sem tocar em outro
  inquilino nem se auto-desativar).

### Validação

Backend: 729 passed. Desktop: 628 passed, 4 xfailed. ruff limpo; auditoria
automática de escopo: 0 funções com filtro cru de filial.

---

## [0.5.56] - 2026-11-30 — Correção: estação consegue se conectar ao servidor

### Instalador / Servidor
- Corrigido erro de conexão da estação: o servidor agora escuta em **0.0.0.0** (todas as interfaces de rede) por padrão, em vez de apenas `127.0.0.1` (localhost).
- Antes, o servidor só aceitava conexões da própria máquina, então as estações não conseguiam se conectar mesmo com o IP correto do servidor na tela de conexão.
- Agora, ao iniciar como servidor (não estação), o PrintGest escuta em todas as interfaces de rede, permitindo que estações conectem via IP (ex.: `192.168.3.34:8000`).
- Se o usuário quiser restringir ao localhost, pode definir `PRINTGEST_API_HOST=127.0.0.1` no `.env` ou ambiente.

### Validação
Backend: 557 passed. Desktop: 614 passed, 4 xfailed. mypy 0, ruff/format limpos. Instalador compilado com ISCC.

---

## [Não publicado] — Reajuste de preços: 5 melhorias de UI/UX

> **Nota:** esta seção **não foi publicada** — as 5 melhorias abaixo foram
> incorporadas na `0.6.0`. Fica no histórico para não perder o registro do
> que mudou.

1. **Abas de Configurações**: de 3 fileiras (4+4+2, com linha órfã) para **2 fileiras de 5** com largura igual.
2. **Card de parâmetros compacto**: 4 campos numa única linha, botões próximos e resumo vivo dos critérios no lugar do espaço vazio.
3. **Defaults explícitos**: `Critério=Todos os produtos`, `Tipo=Percentual (%)`, placeholder do Valor coerente e categoria com item "Selecione a categoria" (antes aparecia vazia/desabilitada sem explicação).
4. **Badge AUDITADO com tooltip** explicando senha obrigatória + trilha de auditoria.
5. **Trilha em tabela densa** com Data, **Usuário**, Critério, Tipo, Valor e Itens; backend passa a devolver `usuario_nome`.

### Validação
Backend: 557 passed. Desktop: 614 passed, 4 xfailed. mypy 0, ruff/format limpos.

---

## [0.5.55] - 2026-11-30 — Correção do instalador (erro `app` não inicializado)

### Instalador
- Corrigido erro de runtime **"An attempt was made to expand the 'app' constant before it was initialized"** ocorrido ao abrir o wizard.
- Causa: a nova opção "Servidor atende estacoes na rede" lia o marcador `rede.txt` com `ExpandConstant('{app}...')` dentro de `InitializeWizard`, que roda antes da constante existir.
- A leitura do marcador foi movida para `CurStepChanged` (`ssPostInstall`), onde `{app}` já está disponível; em instalação interativa o estado vem do checkbox, em silenciosa do marcador.
- Instalador recompilado com ISCC.

---

## [0.5.54] - 2026-11-29 — Reserva, recebimento de pedido e download confiável

### Reserva de estoque, recebimento de pedido e completude (P0/P1)

Origem: análise do Akeneo PIM Community — recomendação de **não adotar o produto**
(licença OSL-3.0 × dual AGPL/comercial, stack PHP/Elasticsearch, features de
workflow/rules são Enterprise). Reaproveitadas apenas ideias de modelagem.

### Backend — P0
- `POST /v1/estoque/reservar` e `/liberar-reserva`: usa `reservado` com `FOR UPDATE`,
  sem baixar o saldo físico; `disponível = saldo − reservado`. Reservas concorrentes
  não estouram o disponível (teste com 8 threads).
- `POST /v1/estoque/pedido-compra/{id}/receber`: soma saldo, grava kardex com
  `OrigemMov.PEDIDO_COMPRA`, atualiza `quantidade_recebida`/`data_recebimento` e
  fecha o pedido quando todos os itens são recebidos. Rejeita recebimento acima
  do pendente (409) e pedidos de outra filial (404).

### Backend — P1
- `GET /v1/estoque/completude`: insumos com categoria/custo/preço faltando —
  completude leve sem EAV nem motor de regras.

### Desktop — P1
- Botões **Reservar** e **Liberar reserva** na aba Movimentação.
- Balão nativo do system tray reaproveitando o sinal `publicada` da central de
  notificações (`core/notificacao_sistema.py`); ausência de tray é silenciosa.

### Download da atualização
- `latest.json` passa a ter `url` apontando para o **asset direto** do instalador
  (a página da tag devolvia HTML e o SHA-256 nunca conferia no download).
- Novo campo `release_url` preserva a página da release para os botões
  "Ver atualização" / "Mais informações" — sem risco de baixar o `.exe` ao
  abrir o navegador.

### Validação
Backend: 557 passed. Desktop: 610 passed, 4 xfailed (1 flaky isolado passa).
mypy 0, ruff/format limpos no backend. CI verde.

---

## [0.5.53] - 2026-11-29 — Estoque operacional, Matriz principal, qualidade e IP da estação

### Correção: IP da estação e `.gitignore`

### Desktop / Instalador
- **Servidor**: o rodapé do PrintGest passa a mostrar o **IP da rede** que as
  estações devem usar (ex.: `192.168.0.10:8000`), com tooltip listando todos os
  IPs e aviso de que `127.0.0.1` só funciona na própria máquina. Antes ele
  mostrava `127.0.0.1` e o operador copiava esse valor para a estação.
- **Estação**: a tela "Conectar ao servidor" rejeita `127.0.0.1`/`localhost`
  com explicação e começa com o campo vazio quando não há endereço configurado.
- **Wizard do instalador**:nova opção **"Servidor atende estações na rede"**
  grava `PRINTGEST_API_HOST=0.0.0.0` no `.env` do servidor (marcador `rede.txt`
  preserva a escolha em atualizações silenciosas). Sem essa opção o servidor
  continua escutando só `127.0.0.1`, como antes.
- Estação: `127.0.0.1`/`localhost` informados no wizard são recusados com aviso
  e o assistente deixa a tela de conexão pedir o IP correto.
- Script de empacotamento e LEIA-ME atualizados.

### Repositório
- `docs/modelos open-source/` adicionado ao `.gitignore` (estudo futuro, não essencial).

### Validação
Desktop: 607 passed, 4 xfailed. Instalador compilado com ISCC (`/Q`) sem erros.

### Testes P1: mutabilidade rigorosa e concorrência

### Qualidade
- `scripts/testes_mutabilidade.py`: 5 strings obsoletas corrigidas (soft-delete,
  kardex, banner de atualização, resumo IBS/CBS, split) — script agora termina
  com **84 mortos, 0 sobreviventes**.
- Split payment passa a exigir soma **exatamente igual** ao total (antes aceitava
  R$ 0,01 de diferença); novo teste de 1 centavo.
- `ProdutoEstoque` é criado por `INSERT ... ON CONFLICT DO NOTHING` + `FOR UPDATE`,
  eliminando a corrida que podia virar 500 na primeira movimentação concorrente.
- Novo `backend/tests/test_concorrencia_estoque.py`: 20 saídas concorrentes contra
  saldo 10 → 10×200/10×409/saldo 0; 8 entradas concorrentes em produto sem
  posição de estoque → 8×200/saldo 8.

### Validação
Mutação 84/84. Backend: 552 passed. mypy 0, ruff/format limpos.

### Correção P1: runtime e CI final

### Desktop
- `QEasingCurve` importado de `PySide6.QtCore` na tela de ativação — eliminava `NameError` ao abrir "Detalhes técnicos" com animações.
- `validar_condicao_pagamento` usa `parcelas` (antes `parcela`, nome inexistente) e trata `None` sem levantar.
- `calcular_preco_com_margem` usa `custo` (antes `valor`, nome inexistente).
- `simular_reajuste` inicializa os acumuladores `valor_antes_total`/`valor_depois_total`.
- Novo `tests/test_dominio.py` cobre as 4 regressões.

### Backend / CI
- Últimos 3 erros de mypy resolvidos com `cast(Any, ...)` (compatível com ruff B010).
- Backend: mypy 0 erros, ruff 0 erros, format ok. Desktop: 603 passed, 4 xfailed.

### Correção P0: Matriz principal e CI verde

### Dados (Neon, backup `br-sparkling-lab-b5kh5x0x` / LSN `0/3EF59A8`)
- Matriz (id 1) passa a `papel=MATRIZ` e permanece como empresa principal
  (CNPJ `11111111000111`); Filial 2 e Filial 3 passam a `empresa_id=1` e
  `papel=FILIAL`. Antes cada uma era uma empresa distinta e só a filial 3
  era MATRIZ.
- Regra no código (`filial_service.atualizar`): a matriz não pode ser
  rebaixada a filial e não pode haver duas matrizes na mesma empresa.

### Backend / CI
- `test_sync_agent_real.py` usa caminho relativo (`Path(__file__)`) em vez de
  `C:\Compart\...` — eliminava 2 erros no Ubuntu.
- Teste de segredo das integrações simula cofre reversível quando DPAPI não
  existe (Linux), mantendo a garantia de máscara em qualquer SO.
- `mypy`: **43 → 0 erros** (108 arquivos). Correções de tipagem sem mudança
  de comportamento em integracao, backup, consolidacao, fiscal, sync, vendas,
  transferencia, producao e balcao.
- `ruff`: 24 → 0 erros no backend; lint do CI separado em duas etapas para
  não mascarar falha do `ruff check`.

### Validação
Backend: 550 passed. `mypy`: 0 erros. `ruff check`/`format`: limpos.

### Estoque habilitado na Matriz e filiais

### Desktop
- A aba **Consulta** deixa de parecer um beco sem saída: o botão **Lançar Movimento (F6)** navega para a aba Movimentação, onde a escrita acontece no kardex. Antes o estado vazio mandava clicar num botão desabilitado.
- Aviso da aba Consulta passa a explicar explicitamente onde gravar; o mesmo vale para Reposição.
- Nova movimentação **Estorno / Devolução de Cliente**: devolve a quantidade ao saldo (via `entrada`) e prefixa o motivo no kardex para rastreabilidade — sem migration.
- O host de Estoque passa a rotear o pedido de navegação das abas pelo identificador da página.

### Validação
Desktop: 599 passed, 4 xfailed.

---

## [0.5.52] - 2026-11-28 — Refinamento do estoque e notificações centralizadas

### Backend — Estoque
- `GET /v1/estoque` e `/resumo` aceitam filtro `status` (`critico`, `atencao`,
  `normal`) com as mesmas regras do status exibido na grade. Resumo passa a
  devolver `atencao`, `normal` e `disponivel_total`.
- Novo `GET /v1/estoque/filiais` (OPERADOR) para o seletor de transferência.
- `TransferenciaOut` passa a incluir `produto_nome`, `filial_origem_nome` e
  `filial_destino_nome`.
- Novo `POST /v1/estoque/pedido-compra`: gera pedido em rascunho a partir da
  reposição, sem movimentar estoque; valida produtos/fornecedor da mesma filial.
- **Sem migration** — nenhuma coluna nova.

### Desktop — Estoque
- Consulta com filtros avançados (Categoria, Status), KPIs de Críticos/Atenção
  e alerta proativo com atalho "Ver críticos".
- Transferência com combos de filial/insumo e confirmação antes de receber
  ou cancelar; grade mostra nomes em vez de IDs.
- "Emitir Pedido" (F9) e "Pedido Consolidado" (F7) na reposição.

### Desktop — Notificações
- Novo sistema central de banners (`ui/notificacoes.py`): uma área única com
  deduplicação por chave, severidades, ações e fechamento não bloqueante.
- Notificação de atualização, alerta de estoque crítico e banners de modo
  leitura/tolerância passam a usar a mesma central.

### Validação
Backend: 549 passed. Desktop: 597 passed, 4 xfailed. ruff limpo nos arquivos
alterados. Instalador único `PrintGest-Setup-0.5.52.exe` (Servidor ou Estação
no wizard).

---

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
  "Consultar financeiro"; a seleção é mantida, um aviso aparece no formulário
  e **Salvar**, **Converter em O.S. (F9)** e avanço de status ficam bloqueados
  até o flag ser desmarcado no cadastro.
- Erro 409 do backend passa a usar o mesmo título/mensagem.

### Validação
Backend: 543 passed. Desktop: 585 passed, 4 xfailed. Mutação: 84/84 mortos
(3 novos). Testes de backend (gate + PDV livre) e desktop (checkbox, modal,
validação).

---

## [0.5.50] - 2026-11-28 — Campos de cadastro sem sobreposição

### Desktop
- Revertido o `ConteudoRolavel` no formulário de cadastros: com
  `minimumSizeHint = 0`, o `QScrollArea` comprimia as linhas em vez de rolar —
  rótulos e campos apareciam cortados/sobrepostos em Clientes, Fornecedores,
  Produtos, Serviços, Funcionários, Fiscal e Estoque.
- Removida a política `QSizePolicy.Fixed` das células do formulário, que
  também contribuía para cortar controles em telas de 768 px.
- Teste de regressão verifica a altura de todos os campos visíveis dos
  cadastros; captura offscreen conferida.

### Validação
Backend: 541 passed. Desktop: 582 passed, 4 xfailed. Mutação: 81/81 mortos.

---

## [0.5.49] - 2026-11-28 — Cadastros alinhados e fim dos popups de erro inesperado

### Desktop
- Corrigido o erro `AttributeError: 'list' object has no attribute 'get'` ao
  abrir **Configurações > IBS/CBS**: o cliente agora normaliza o envelope
  `ListaResponse` como as demais listagens.
- Corrigido o `RuntimeError: Internal C++ object (ElideLabel) already deleted`
  ao trocar de aba em Configurações: pedidos pendentes da aba anterior são
  cancelados no `deleteLater`, e erro dentro de callback de tarefa é logado
  em vez de vazar como popup global.
- Alinhamento comum dos formulários: rótulos no topo da célula, campo ímpar
  ocupando a linha inteira, campos ocultos não reservando coluna (ex.: Tipo em
  Serviços) e folga por seção.
- Categorias: nome e descrição em linhas próprias. Funcionários: data com
  largura mínima e atalhos espaçados, observações em linha própria. Caixa:
  painel de Movimento/Fechamento rolável. Reajuste de Preços: prévia com
  altura limitada, sem comprimir o card de parâmetros.

### Validação
Backend: 541 passed. Desktop: 581 passed, 4 xfailed. Mutação: 81/81 mortos
(3 novos). Testes de regressão para envelope, callbacks e alinhamento.

---

## [0.5.48] - 2026-11-28 — Orçamento sem sobreposição e rastreabilidade de pagamento

### Desktop
- Editor de itens de O.S./Orçamento troca a grade rígida de 6 colunas por
  `FlowLayout`: campos e botões quebram linha em vez de serem cortados.
- Estado vazio da tabela com `raise_()` — a instrução "Nenhum item" não fica
  atrás do cartão do editor.
- Formulário rolável reserva margem para a barra vertical e folga inferior;
  totais do rodapé usam `ElideLabel` (uma linha, com tooltip) e não espremem
  os botões.
- Modal de detalhes da venda mostra **natureza do pagamento**, **sinal/entrada**,
  **saldo em aberto**, tabela de formas (split) e tabela de lançamentos com
  descrição, quem registrou e quando.
- Lista de O.S./Orçamentos ganha colunas Sinal e Saldo; o formulário mostra o
  saldo registrado no servidor e a origem (Orçamento Nº ...) quando aplicável.

### Backend
- `VendaOut` passa a expor, somente em leitura, `valor_sinal`, `saldo` e
  `lancamentos` (conta_receber da venda, filtrada por `filial_id`), além do nome
  de quem baixou cada lançamento. Nenhuma regra de cálculo, caixa ou split
  payment foi alterada; sem migration.

### Validação
Backend: 541 passed. Desktop: 575 passed, 4 xfailed. Mutação: 78/78 mortos
(3 novos). Testes de regressão de layout e de rastreabilidade nos dois lados.

---

## [0.5.47] - 2026-11-28 — Instalador único (Servidor/Estação no wizard)

### Instalador
- Um único `PrintGest-Setup-<versão>.exe` contém desktop e Local API Service.
  O wizard pergunta se a máquina é **Servidor** ou **Estação**.
- As credenciais do Neon (`DATABASE_URL`, tenant, chaves de integração) são
  gravadas no disco **somente no modo Servidor**, a partir de um template que
  é removido em ambos os modos ao final da instalação. Na Estação só é gravado
  `PRINTGEST_API_URL` + `PRINTGEST_MODO_ESTACAO`.
- O modo escolhido fica em `modo.txt`, permitindo que atualizações silenciosas
  (`/VERYSILENT`) preservem o papel da máquina sem exibir o wizard.
- Mesmo diretório/AppId para os dois modos; máquinas com o pacote Estação
  antigo devem ser desinstaladas antes.
- `latest.json` passa a descrever o instalador único, eliminando a ambiguidade
  entre os dois manifests anteriores.

### Validação
Regra do instalador validada (novas checagens de modo e de credenciais).
Backend: 540 passed. Desktop: 569 passed, 4 xfailed. Mutação: 75/75 mortos.

---

## [0.5.46] - 2026-11-27 — Topologia servidor/estações e instalador Estação

### Desktop
- Estação não consulta mais `latest.json`: o manifesto publicado descreve o
  **instalador servidor** e avisar a estação poderia trocar o papel da máquina.
  Atualização de estação passa a ser feita reinstalando o pacote Estação.
- `main.py` repassa o papel de estação à Tela Principal; opção manual
  "Verificar atualização" oculta nesse modo.

### Documentação
- `docs/topologia_homologacao.md`: um servidor por CNPJ/licença (a chave tem
  cota de ativações e o reset M2M é feito no RedGest), configuração do
  `PRINTGEST_API_HOST` e da TCP 8000, instalação das estações, exclusões do
  Kaspersky e passos de diagnóstico.
- Publicado o instalador `PrintGest-Setup-0.5.46Estacao.exe` ao lado do
  instalador servidor.

### Validação
Backend: 540 passed. Desktop: 569 passed, 4 xfailed. Mutação: 75/75 mortos
(1 novo). Testes de regressão para a estação não baixar o Setup servidor.

---

## [0.5.45] - 2026-11-27 — Layout do PDV: formas de pagamento e estado vazio

### Desktop
- As 6 formas de pagamento usam `FlowLayout` e ocupam a largura toda do painel:
  PIX, Boleto e Fiado não ficam mais cortados pela barra vertical (rolagem
  horizontal do painel é desligada).
- Instrução do estado vazio ("Busque um produto/serviço e pressione Enter...")
  passa a ocupar a largura da grade e quebra corretamente, sem corte.
- Margem à direita no formulário rolável evita que os campos fiquem sob a
  barra vertical; `Parcelas/Valor recebido/Troco/Desconto` reorganizados em
  duas colunas equilibradas.

### Validação
Backend: 540 passed. Desktop: 568 passed, 4 xfailed. Mutação: 74/74 mortos
(1 novo). Captura offscreen conferida; teste de regressão para os 6 toggles em
1280×720 e 1920×1080.

---

## [0.5.44] - 2026-11-27 — Estações/Consolidação e log do daemon

### Backend
- `/v1/plataforma/estacoes` e `/v1/plataforma/filiais` passam a usar o mesmo
  envelope `{"data": ...}` das demais rotas. Antes, o desktop tentava ler
  `resp.json()["data"]` num corpo cru e mostrava o erro `'data'`.
- Uvicorn não substitui mais os handlers de arquivo do daemon (`log_config=None`)
  e seus loggers propagam para o arquivo rotativo sanitizado: access log e
  erros do servidor deixam de se perder nos streams `DEVNULL`.

### Desktop
- Aba Consolidação consulta o cofre antes de acessar o Neon: sem URL para a
  filial, mostra "Consolidação não configurada" no lugar de popup de erro.
  Admin pode informar/remover a URL do role da filial na própria aba (campo de
  senha; gravada cifrada, nunca em `.env`, banco ou log).
- Mascaramento de log alinhado ao backend (chaves de licença/produto, DSN,
  `chave_licenca`, `database_url`, `redgest_url`, `sk_/rk_`). Corrigido o
  `IndexError` ao mascarar chaves de produto sem grupo de captura.

### Validação
Backend: 540 passed. Desktop: 566 passed, 4 xfailed. Mutação: 73/73 mortos
(4 novos). Documentação: `docs/logging_erros.md`.

---

## [0.5.43] - 2026-11-27 — Parametrização IBS/CBS (LC 214/2025)

### Backend
- Nova tabela `ibs_cbs_aliquota` com alíquotas **informadas pelo contador** para
  o CNAE da gráfica (CBS, IBS-UF, IBS-município, vigência e fonte). O sistema não
  gera nem sugere valor padrão; fonte `receita` é apenas declarativa (conferência
  na calculadora oficial da Receita Federal).
- Endpoints `GET/POST /v1/config/ibs-cbs-aliquotas` e
  `PUT /v1/config/ibs-cbs-aliquotas/{id}/encerrar` (somente ADMIN, escopo da
  empresa da filial). Validação: ao menos uma alíquota, vigência fim > início,
  CNAE + início únicos (409).
- `documento_fiscal.ibs_cbs_snapshot` guarda as alíquotas vigentes na emissão.
  O resumo fiscal expõe `ibs_cbs_parametrizado` para a tela.
- O bloco `ibs_cbs` **só** vai ao gateway quando
  `PRINTGEST_FISCAL_ENVIAR_IBS_CBS=true` (padrão `false`). Nenhuma chave antiga
  do payload, contingência ou cálculo de impostos legado foi alterado.
- Migration aditiva `f2a4b8c9d0e1` aplicada ao Neon com backup em branch
  `br-shiny-bread-b52l4cd9` (LSN 0/3CDA7D0).

### Desktop
- Aba `Configurações > IBS/CBS` para registrar alíquotas com vigência (F10),
  sem valores sugeridos.
- Documento fiscal exibe seção "Reforma Tributária" com o snapshot; tela de
  contingência mostra badge `IBS/CBS NÃO PARAMETRIZADO` quando não há alíquota
  vigente.

### Validação
Backend: 538 passed. Desktop: 561 passed, 4 xfailed. Mutação: 69/69 mortos
(3 novos). Documentação: `docs/ibs_cbs_reforma_tributaria.md`.

---

## [0.5.42] - 2026-11-27 — Split payment e melhorias UX do PDV

### Backend
- Tabela `venda_pagamento` (uma linha por forma) com migration aditiva
  `d0e1f2a4b8c9` aplicada ao Neon com backup em branch; soma das formas deve
  fechar com o total da venda. `forma_pagamento` permanece como principal para
  compatibilidade com fiscal/relatórios/sync.

### Desktop
- Toggles grandes de forma de pagamento e botão "+ Adicionar forma de pagamento".
- Finalizar em destaque ao primeiro item, lupa na busca, item avulso com borda
  tracejada, lixeira 40 px por linha, destaque de desconto no carrinho.
- Indicador online/offline no cabeçalho do PDV e explicação da regra de preço
  no painel de totais.

### Validação
Backend: 532 passed. Desktop: 558 passed, 4 xfailed. Mutação: 66/66 mortos
(3 novos). Documentação: `docs/split_pagamento_pdv.md`.

---

## [0.5.41] - 2026-11-27 — VF unitário ou total do fornecedor

### Backend
- `vf_tipo` (`unitario` padrão / `total`) em cotações e itens de fornecedor;
  snapshot passa a registrar `quantidade`, `vo_unitario` e `vo_total`.
- Com VF total, o total da linha vem do VO calculado sobre o montante e **não**
  é recalculado como unitário arredondado × quantidade.
- Migration aditiva `a7b8c9d0e1f2` aplicada ao Neon com backup em branch.

### Desktop
- Checkbox "VF é o total da quantidade" na grade de itens e no modal de
  cotações; comparativo mostra natureza do VF, unitário e total.
- Correção de renderização no editor de inclusão de itens: rótulo empilhado
  sobre cada campo (sem sobreposição), aplicado também ao novo checkbox.

### Validação
Backend: 527 passed. Desktop: 548 passed, 4 xfailed. Mutação: 63/63 mortos
(3 novos).

---

## [0.5.40] - 2026-11-26 — Orçamento com precificação transparente

- Redesign da tela de orçamento e da grade de itens (commit `2deb8c6`,
  origem: fluxo de trabalho paralelo): precificação transparente no orçamento,
  ajustes em `grade_itens.py`, `os.py`, `os_service.py` e testes associados.
- Esta versão consolida esse trabalho com a exclusão nas telas de cadastro,
  notificações e watchdog entregues na v0.5.39.

### Validação
Backend: 521 passed. Desktop: 544 passed, 4 xfailed.

---

## [0.5.39] - 2026-11-26 — Exclusão nas telas de cadastro e notificações remanescentes

### Desktop — exclusão
- Botão **Excluir** (tecla Del) em `PaginaCrud`, disponível em produtos,
  serviços, clientes, fornecedores e estoque. Confirmação explica que é
  **soft delete** (desativa, não apaga). Desabilitado em modo leitura e sem
  seleção. Estoque chama `DELETE /v1/produtos/{id}` (escolha do usuário).

### Desktop — notificações (M1/M2/M3)
- Banner de modo leitura único no topo, reativo a mudança da licença em runtime;
  falha do daemon local deixa de ser silenciada em modo leitura.
- Confirmação de atualização explicita o modo leitura (a atualização continua
  disponível para regularizar a licença).
- Motivos antes descartados agora aparecem em tooltips (licença, ativação,
  login e consulta de caixa no PDV).

### Desktop — inicialização
- Watchdog: ao detectar daemon offline, tenta reanimá-lo uma vez por ciclo
  (30 s); em estação não tenta. Falha de boot agora loga ERROR e avisa.

### Validação
Desktop: 544 passed, 4 xfailed. Mutação: 60/60 mortos (9 novos).

---

## [0.5.38] - 2026-11-25 — Acessibilidade de notificações (M4/M5)

### Desktop
- Banner de atualização: `accessibleName` no aviso e em todos os botões,
  tooltips explicativos, mnemonics (Alt+I/V/N) e texto das melhorias fora da
  ordem de Tab (`NoFocus`).
- Botão "⋯" da grade de vendas ganhou tooltip e nome acessível.
- Tema: regra de foco visível para `QPushButton`/`QToolButton` (`:focus` e
  `:focus-visible`), não apenas hover/pressed.
- Menu "Verificar atualização" ganhou atalho `Ctrl+Alt+U` e `statusTip`.

### Validação
Desktop: 515 passed, 4 xfailed. Mutação: 54/54 mortos (3 novos).

---

## [0.5.37] - 2026-11-25 — Rótulo de 423 e mascaramento na UI (A1/A2)

### Desktop
- `core/notificacao.py`: `titulo_erro()` distingue 423 de **bloqueio por
  tentativas** ("Usuário bloqueado") de 423 de **licença em modo leitura** —
  antes tudo era rotulado "Modo leitura" em 7 telas.
- `Api` guarda `ultimo_erro` (mascarado) e o PDV usa o `detail` do backend para
  explicar o bloqueio ao operador.
- `mensagem_segura()` aplica as máscaras do log a diálogos e tooltips: erro
  inesperado, `_sem_daemon`, tooltip de retry do resumo, chave/último erro da
  licença e diagnóstico da tela de modo leitura.
- `ApiError` já nasce mascarado na origem, cobrindo todas as telas sem exigir
  alteração em cada callback.

### Validação
Desktop: 512 passed, 4 xfailed. Mutação: 51/51 mortos (3 novos).

---

## [0.5.36] - 2026-11-25 — Instalação da atualização em um clique (Fase 2)

### Desktop
- Botão "Instalar atualização" no banner: confirmação, download validado por
  SHA-256 em `%LOCALAPPDATA%\PrintGest\updates` e disparo do Setup em processo
  destacado (`/VERYSILENT /NORESTART`).
- Gate de RBAC: somente ADMIN/GERENTE no servidor; qualquer usuário em estação.
- Falhas de download/hash geram aviso com alternativa manual — nada é executado
  e a sessão não é alterada.
- **Instalador sem assinatura**: o SmartScreen pode avisar; isso é informado ao
  usuário antes de instalar.

### Instalador
- `PrintGest.iss`: remoção de `skipifsilent` na `[Run]` para reabrir o app ao
  fim da instalação silenciosa.
- **Correção crítica (auditoria):** em modo estação, uma atualização silenciosa
  regravava o `.env` com `PRINTGEST_API_URL=` vazio, apagando o endereço do
  servidor. `CurStepChanged` agora preserva o `.env` existente quando a página
  do assistente não aparece; o validador do instalador verifica a guarda.

### Desktop
- Banner de atualização fechado volta a aparecer em uma nova checagem manual.

### Validação
Desktop: 504 passed, 4 xfailed. Mutação: 48/48 mortos (4 novos).

---

## [0.5.35] - 2026-11-25 — Aviso de nova versão (Fase 1)

### Desktop
- Manifesto `latest.json` publicado como asset da release (versão, arquivo,
  SHA-256, data, URL e notas), gerado automaticamente pelo `empacotar.ps1`.
- Checagem assíncrona no boot via `tarefas.rodar`, fora do daemon e sem token;
  falha de rede/404/manifesto inválido vira `None` e só vai para o log.
- Comparador SemVer por tupla de inteiros; validação de `github.com` na URL.
- Banner não bloqueante no topo com até 3 notas e botões que abrem a release
  no navegador; ação "Verificar atualização" no menu do usuário.
- Widget resgatado de `ui/widgets/` (colidia com `ui/widgets.py` e era
  excluído do bundle) para `ui/widgets_atualizacao.py`.
- **Não há download nem instalação automática** — ver
  `docs/atualizacao_notificacao.md`.

### Validação
Desktop: 493 passed, 4 xfailed. Mutação: 44/44 mortos (3 novos).

---

## [0.5.34] - 2026-11-24 — Fichas de consumo e custo de produção (Fase V2)

### Banco de dados
- Migration aditiva `f6a7b8c9d0e1`: `ficha_consumo` e `os_item_consumo`.
  **Aplicada ao Neon com backup em branch** — ver
  `docs/migration_fichas_consumo_v2.md`.

### Backend
- `GET|POST /v1/producao/fichas` (escrita GERENTE+) com vigência, perda
  percentual e custo de processo; insumo precisa ser produto com estoque.
- `GET /v1/producao/produtos/{id}/custo`: custo unitário, margem bruta e
  consumo previsto por unidade.
- Custo e margem passam a compor o `regra_aplicada` de venda/OS quando há
  ficha vigente.
- Consumo previsto congelado ao entrar em produção; baixa real por
  `POST /v1/producao/os/{id}/itens/{id}/baixar-consumo`, com UPDATE atômico,
  kardex `OrigemMov.ORDEM_SERVICO`, marcação de `executado` e guarda de
  idempotência por `baixado_em`.

### Validação
Backend: 521 passed (12 novos testes). Mutação: 41/41 mortos.

---

## [0.5.33] - 2026-11-24 — Regras de preço com vigência (Fase V1)

### Banco de dados
- Migration aditiva `e5f6a7b8c9d0`: `tabela_preco`, `regra_preco` e colunas
  JSONB `preco_snapshot` em item de venda e de OS. Nenhuma coluna existente é
  alterada e nenhum dado é apagado. **Aplicação em produção depende de
  autorização e backup** — ver `docs/migration_regras_preco_v1.md`.

### Backend
- CRUD de tabelas e regras em `/v1/precificacao` (leitura OPERADOR+, escrita
  GERENTE+), sempre no escopo da filial do inquilino.
- Resolução por precedência cliente → filial → padrão, com vigência e
  prioridade; sem regra vigente o comportamento legado permanece.
- Venda/orçamento/OS passam a usar a regra persistida no servidor, ignorando
  o `valor_unitario` enviado pelo cliente.
- `POST /regras/{id}/suceder` encerra a regra e cria outra com nova vigência
  (a regra usada em documento nunca é editada).
- Snapshot da regra (origem, vigência, faixa e explicação) gravado no item e
  devolvido em venda/OS; sobrevive a um GET.

### Validação
Backend: 509 passed (9 novos testes). Desktop: 476 passed, 4 xfailed.
Mutação: 35/35 mortos. Migration aplicada ao Neon com backup em branch.

---

## [0.5.32] - 2026-11-24 — Motor de preço integrado em venda/OS (Fase V0)

### Backend
- `regra_preco` opcional nos itens de `POST /v1/vendas` e `POST|PUT /v1/os`:
  quando enviada, o **servidor** calcula unitário e total com o motor de
  variações e ignora o `valor_unitario` informado pelo cliente.
- Sem regra, o comportamento legado é preservado (compatibilidade com o PDV
  atual e com os payloads existentes). Itens `FORNECEDOR` continuam com o preço
  soberano da cotação.
- `explicacao` da linha devolvida na resposta de venda/OS (transiente: não é
  coluna e não sobrevive a um GET enquanto a regra não for persistida).
- Quantidade fracionária com regra é recusada com 422 — nunca convertida com
  `int()` silencioso (evita mudar faixa e baixa de estoque).
- Nenhuma migration nova.

### Validação
Backend: 500 passed (12 novos testes de integração).
Desktop: 476 passed, 4 xfailed. Mutação: 31/31 mortos.

---

## [0.5.31] - 2026-11-24 — Motor de preço de variações (Fase V0)

### Backend
- `app/services/precificacao_variacao.py`: cálculo de preço **determinístico e
  puro** com faixas (`TODA_A_QUANTIDADE` e `PROGRESSIVA`), modificadores na
  ordem multiplicador → acréscimo unitário → acréscimo fixo → mínimo, unitário
  com 4 casas e total `ROUND_HALF_UP` em 2 casas.
- `PRECO_NAO_CADASTRADO` quando não há regra (nunca preço zero em silêncio),
  validação de faixas contínuas, precedência cliente/filial/padrão, rateio de
  desconto com resíduo na última linha e `explicacao` da linha (RF-VR-14).
- `POST /v1/variacoes/preco/simular`: simula sem gravar e continua disponível
  em modo leitura da licença.
- Nenhuma migration nova: regras são passadas como dados até a persistência
  de `tabela_preco`/`regra_preco` (Fase V1).

### Documentação
- `docs/fluxo_variacoes_produtos_servicos.md`: anotação do status de cada
  RF-VR (implementado/parcial/proposta) e do andamento das fases.

### Validação
Backend: 488 passed (25 novos testes, tabela de casos T-VR-02 a T-VR-08).
Desktop: 476 passed, 4 xfailed. Mutação: 27/27 mortos.

---

## [0.5.30] - 2026-11-24 — Funcionários, usuários e permissões

### Backend
- Login recusa usuário inativo com 401 (sem enumeração de logins).
- Bloqueio por tentativas reforçado em toda requisição autenticada (423), com
  revogação imediata de sessões abertas.
- Reset de senha por admin limpa `falhas_login`, `bloqueado_em` e
  `primeiro_acesso`; o token da própria operação é preservado (admin não se
  desloga ao redefinir a própria senha).
- Novo endpoint `POST /v1/usuarios/{id}/desbloquear` (ADMIN).
- Excluir funcionário desativa o usuário vinculado e revoga suas sessões
  (tolerando FKs antigas divergentes).
- `PUT /v1/funcionarios/{id}` com corpo vazio retorna 400 em vez de 500.

### Desktop
- Restauração de sessão trata 423 como revogação (limpa a cópia local e abre o
  login com a mensagem do backend), não como daemon fora do ar.

### Validação
Backend: 463 passed. Desktop: 476 passed, 4 xfailed.
Mutação: 22/22 mortos. Relatório: `docs/auditoria_usuarios_funcionarios.md`.

---

## [0.5.29] - 2026-11-22 — Log detalhado de todos os erros

### Backend
- Handlers centralizados logam todo `HTTPException` (400/401/403/404/409/503),
  422 do Pydantic, 423/403 dos middlewares e 500 com traceback — com método,
  path, status, filial, usuário, `request_id` e `detail`.
- `app/core/log_seguranca.py`: máscaras centralizadas (Bearer, tokens, senhas,
  URL de banco com credenciais, chaves de licença); filtro aplicado a console
  e arquivo, inclusive ao traceback.
- Arquivo rotativo configurável em **todo** ambiente (`PRINTGEST_LOG_*`).

### Desktop
- `logs/printgest.log` rotativo; `_Worker`, `ApiError` e `sys.excepthook`
  gravam tipo, status e traceback (com sanitização).

### Validação
Backend: 455 passed. Desktop: 475 passed, 4 xfailed.
Mutação: 17/17 mortos.

---

## [0.5.28] - 2026-11-22 — Integridade e propagação de variantes

### Banco de dados
- Migration `d4e5f6a7b8c9` aplicada no Neon: `UNIQUE(filial, pai, atributos)`
  e FK composta `(produto_pai_id, filial_id)` com `ON DELETE RESTRICT`.
- Pré-checagem: 0 duplicatas, 0 pais cross-tenant. Backup: branch
  `backup-pre-migration-variantes-20261122`.

### Novidades
- Propagação explícita de preço/custo/mínimo do pai às variantes ativas
  (`POST /v1/produtos/{id}/propagar-preco`, GERENTE+) com botão na tela e
  eventos de sync por filha.

### Validação
Backend: 449 passed. Desktop: 471 passed, 4 xfailed.
Mutação: 15/15 mortos.

---

## [0.5.27] - 2026-11-22 — Gestão completa de variantes de produtos

### Novidades
- Filtro **server-side** `somente_variantes=true` com paginação/total corretos.
- Formulário da filha mostra pai/SKU/UUID (somente-leitura) e permite editar
  tamanho/marca/cor; pai e SKU permanecem imutáveis no backend.
- Confirmação com contagem antes de gerar; preço e código de barras por
  variante no diálogo.
- RBAC de preço na geração: só GERENTE+ pode enviar `preco_venda` no payload.
- Reativação de filha emite evento de sync; erros 401/403/409 específicos.

### Validação
Backend: 446 passed. Desktop: 470 passed, 4 xfailed.
Mutação: 13/13 mortos. Nenhuma migration nova.

---

## [0.5.26] - 2026-11-20 — Melhorias em variações de produtos

### Novidades
- Diálogo estruturado de variações: combos com domínios do catálogo,
  preview do SKU gerado, dedupe local, remoção e OK desabilitado sem
  combinações. Substitui o campo de texto livre.
- Grade de produtos distingue variante filha com prefixo `↳` no Item e
  oferece filtro **Variações** (`produto_pai_id`).

### Validação
Desktop: 468 passed, 4 xfailed. Backend: 443 passed.

---

## [0.5.25] - 2026-11-20 — Auditoria do cadastro de produtos e variações

### Corrigido
- Formulário reordenado: preço e estoque aparecem antes das fotos (antes
  ficavam abaixo da dobra em 768px).
- Coluna Ref alargada (`#00004` não vira mais `#00…`).
- Botão "Gerar variações" só é habilitado com um produto salvo selecionado.
- Diálogo de variações passa a sugerir tamanhos/marcas/cores já usados no
  catálogo e avisa sobre idempotência.

### Validação
Desktop: 465 passed, 4 xfailed. Backend: 443 passed.
Medições em `docs/auditoria_cadastro_produtos.md`.

---

## [0.5.24] - 2026-11-20 — Execução silenciosa do console/daemon

### Verificado
- O daemon **já roda sem console visível** quando iniciado pelo desktop
  (`CREATE_NO_WINDOW | DETACHED_PROCESS` + DEVNULL nos 3 streams). O console
  só aparece ao abrir `PrintGestAPI.exe` direto no Explorador (suporte).
- `taskkill /IM`, diagnóstico HTTP/JSON, fechamento das 23:00 e modo estação
  não dependem de console. Auto-update é código morto.
- Serviço do Windows foi descartado: quebra zero-UAC, cofre DPAPI por usuário
  e a regra de atualização do instalador.

### Endurecido
- `run_server.py` instala `RotatingFileHandler` (5 MB × 3) **antes** do
  `basicConfig()` e substitui `stdout/stderr` nulos — pré-requisito para
  trocar o spec para `console=False` sem travar no startup.
- `licensa_service.py` e `backup_service.py` passam `CREATE_NO_WINDOW` nos
  processos-filho (sem flash de janela).

### Validação
Backend: 443 passed. Desktop: 461 passed, 4 xfailed.

---

## [0.5.23] - 2026-11-20 — Auditoria do sidebar (altura, espaçamento e links)

### Corrigido
- Colapso em 1024×768 escondia todos os links do menu — trilho de 64 px agora
  mantém os 17 botões visíveis com rótulos curtos e tooltips completos.
- Menu do ADMIN com fonte maior/DPI 125% podia cortar o grupo SISTEMA —
  lista envolvida em `QScrollArea` com rolagem sob demanda.
- Relatórios granulares abriam "Em construção" — agora abrem o host na aba
  correta; ids sem implementação foram removidos do RBAC.
- BuscaGlobal e atalhos F2/F3 eram anunciados para CAIXA sem permissão;
  sinal `abrir_registro` agora seleciona o registro no módulo de destino.
- `/v1/fornecedores` passou a exigir GERENTE+ (alinhado ao menu).

### Validação
Backend: 439 passed. Desktop: 461 passed, 4 xfailed.
Medições em `docs/auditoria_sidebar.md` via `scripts/medir_sidebar.py`.

---

## [0.5.22] - 2026-11-20 — Licenciamento AGPL-3.0 + comercial e Apache-2.0

### Licenças
- Produto (backend, desktop/PDV, instalador, scripts): **AGPL-3.0-only** ou
  licença comercial (`LicenseRef-PrintGest-Commercial`).
- Componentes reutilizáveis (domínio, envelopes, segurança): **Apache-2.0**.
- Arquivos adicionados: `LICENSE`, `LICENSE-APACHE-2.0`,
  `LICENSE-COMMERCIAL.md`, `LICENCIAMENTO.md`, `NOTICE`,
  `THIRD_PARTY_NOTICES.md`; cabeçalhos SPDX nos arquivos mapeados.
- Instalador agora inclui a pasta `Licencas` com todos os avisos.
- README documenta a distinção entre licença de código e ativação do produto.

### Validação
Backend: 439 passed. Desktop: 455 passed, 4 xfailed.

---

## [0.5.21] - 2026-11-20 — Migration de integridade de produtos

### Banco de dados
- Migration `c2d3e4f5a6b7` **aplicada no Neon**: índices únicos parciais
  `uq_produto_uuid` e `uq_produto_codigo_barras`, e `CHECK`
  `ck_produto_servico_sem_estoque`.
- Pré-checagem: 0 duplicatas e 0 serviços com estoque. Backup: branch
  `backup-pre-migration-produtos-20261120` (snapshot indisponível por limite).
- Erros de constraint traduzidos (400 para serviço com estoque; 409 para
  uuid/código de barras duplicados).

### Validação
Backend: 439 passed. Desktop: 455 passed, 4 xfailed.

---

## [0.5.20] - 2026-11-20 — Auditoria de mutabilidade de produtos/variações

### Novidades
- `scripts/testes_mutabilidade.py`: harness de mutation testing com 11 mutantes
  sobre regras de produtos, variações, RBAC, kardex e cache do PDV. Resultado:
  **11 mortos, 0 sobreviventes**. Restauração dos arquivos em `finally`.
- Campos de identidade (`sku`, `uuid`, `produto_pai_id`, `tipo`) passaram a ser
  imutáveis via `PUT /v1/produtos/{id}` (400 se alterados; 200 se reenviados
  iguais). Saldo de estoque não é alterável por cadastro.

### Validação
Backend: 437 passed. Desktop: 455 passed, 4 xfailed. Nenhuma migration nova.

---

## [0.5.19] - 2026-11-20 — Verificação de produtos, serviços, variações e estoque

### Corrigido
- Serviço não pode mais gerar variações com estoque (backend 400, botão
  oculto na tela de Serviços); filha é sempre produto acabado.
- `prefixo_sku` de 21–30 caracteres não gera mais 422.
- Preço passou a exigir GERENTE no backend (antes só a UI bloqueava).
- Soft-delete do produto pai desativa as variantes filhas.
- Kardex de venda usa quantidade negativa em SAIDA (padrão do módulo).
- Variação sem atributo rejeitada; regerar após exclusão reativa a filha.
- `codigo` da filha com mais entropia; conflito vira 409 com rollback.
- Tela de produtos trata 401/403/423; PDV resolve SKU pelo cache local.

### Validação
Backend: 434 passed. Desktop: 455 passed, 4 xfailed. Nenhuma migration nova.

---

## [0.5.18] - 2026-11-20 — Cenários financeiros reais (caixa, sinal, restante e parcelas)

### Corrigido
- Fechar caixa sem valor informado: API e tela agora permitem conferência
  dispensada (backend adota o valor esperado). Resolve dias sem lançamento.
- Venda com sinal/adiantamento contava o dinheiro **duas vezes** no caixa —
  agora entra `valor_total − sinal`.
- Cliente que pagou só o sinal: o restante passa a ser `ContaReceber` ABERTA;
  `valor_sinal` reflete o valor realmente recebido e `OsOut.saldo` tem lastro.
- Boleto parcelado gera N títulos (`parcela`/`total_parcelas`); FIADO gera
  conta a receber em vez de ficar fora do financeiro.
- Baixa de `ContaReceber` (parcial/total) agora gera `MovimentoCaixa` de
  entrada com `conta_receber_id`.

### Validação
Backend: 426 passed. Desktop: 451 passed, 4 xfailed. Nenhuma migration nova.

---

## [0.5.17] - 2026-11-19 — Auditoria do fluxo de Caixa

### Corrigido
- Botões Abrir/Lançar/Fechar nunca reabilitavam após sucesso (só no erro) —
  agora o estado dos botões é derivado do caixa; campos limpos a cada ciclo.
- Abertura concorrente devolvia 500 (índice único estourava) — agora 409.
- Fechamento/movimento concorrentes usam `SELECT ... FOR UPDATE`.
- Sangria acima do saldo é rejeitada com 400.
- Caixa de outro usuário da mesma filial não pode ser lido/movimentado/fechado.
- Fechamento automático das 23:00 não pula mais o dia por janela de 60 s.
- Arredondamento da conferência alinhado ao backend; extrato com guarda de
  sequência; 423 de usuário bloqueado com título correto.

### Validação
Backend: 420 passed (7 novos de lógica). Desktop: 450 passed, 4 xfailed.

---

## [0.5.16] - 2026-11-19 — Verificação de Fiscal e Integrações

### Corrigido
- Tela de Integrações não listava nada (`KeyError: 'meta'` no cliente vs
  envelope do backend), com falso "salvo". Envelope padronizado.
- Atalhos fiscais tinham RBAC invertido: operador abria e levava 403; caixa
  era barrado. Agora segue `require_perfis(CAIXA, GERENTE, ADMIN)`.
- Gateway cadastrado em Integrações não era usado como URL/credencial —
  emissão e consulta passam a priorizar a integração da filial; cache de
  disponibilidade por filial/URL (isolamento multi-tenant).
- `eventos_integracao` aceita a lista crua do backend.
- Novo botão **Reemitir** na tela Fiscal (bloqueado em modo leitura).
- Status 401/403/423/409 tratados; "Testar conexão" bloqueado em modo leitura.
- Sanitização de segredos reforçada em mensagens do gateway; contingência
  passou a contar como pendência.

### Validação
Backend: 413 passed. Desktop: 445 passed, 4 xfailed.

---

## [0.5.15] - 2026-11-19 — Verificação das telas de Estoque e Caixa

### Corrigido
- Tela de Transferências quebrava ao abrir (imports missing) e a grade ficava
  vazia (`Api.listar_transferencias` não normalizava o envelope `data/total`).
- Operador podia abrir a tela de Caixa no desktop, mas levava 403 no backend
  — RBAC de Caixa agora é não hierárquico, como `require_perfis`.
- Kardex de transferência gravava `saldo_anterior` lido após o UPDATE
  (saída 3 de 10 virava 7→4); agora registra 10→7.
- Status 409/401/423 passaram a ser tratados em Estoque/Caixa; erro do resumo
  de estoque não é mais silencioso.
- Transferência valida IDs/quantidade (`2,5` aceito), trava duplo POST e
  mostra colunas/estados que realmente existem no contrato.
- `meta.total` da listagem de transferências agora é o total real.

### Validação
Backend: 409 passed. Desktop: 440 passed, 4 xfailed.

---

## [0.5.14] - 2026-11-19 — Verificação do fluxo de Orçamento

### Corrigido
- **PUT de orçamento apagava cotações, `snapshot_preco` e rastreio de
  terceirizado** (`delete-orphan` ao substituir a lista de itens). Agora os
  itens são mesclados por `id`; a conversão em O.S. continua funcionando.
- Edição de cliente avulso podia trocar o nome por um cliente cadastrado
  (autocomplete repovoava o combo). Texto avulso preservado em 3 camadas.
- Formas de pagamento do desktop divergiam do enum do banco
  (`transferencia/cheque/outro` geravam 422; faltava `fiado`). Fonte única
  alinhada ao enum `forma_pagamento` do Postgres.
- `_api.usuario()` era chamado como método (é `@property`) — padrões de
  vendedor/atendente nunca eram aplicados.
- Erros 422 exibiam o repr bruto do Pydantic; agora mostram mensagens legíveis.
- `OsUpdate` valida cliente/avulso; rótulos/tooltips de orçamento corrigidos.

### Validação
Backend: 407 passed (3 novos de persistência). Desktop: 436 passed, 4 xfailed.

---

## [0.5.13] - 2026-11-19 — Verificação das chamadas do PDV

### Novidades
- Router de leitura **`/v1/pdv/*`** (somente GET, CAIXA-safe): catálogos de
  clientes, produtos, funcionários e operadores sem o teto de 200 e sem exigir
  OPERADOR/ADMIN. Projeção de operadores expõe só `id`, `nome` e `login`.

### Corrigido
- PDV com perfil CAIXA exclusivo via combos/grade vazios (403 silencioso nos
  catálogos) — agora usa os espelhos de leitura.
- `limit=1000` era cortado para 200; catálogo completo agora carrega por inteiro.
- 409 de "Caixa fechado" era rotulado como "Estoque insuficiente" — mensagem do
  servidor agora é respeitada.
- "Limpar filtros" deixava o histórico em "Finalizadas" e chamava
  `CampoBusca.definir()` inexistente — volta a "Todas" com uma recarga.
- Coluna Fiscal e detalhe da venda mostravam "—" mesmo após emissão da NFC-e.
- 401/423 durante o PDV avisam sem derrubar a sessão.
- Resumo consolidado sobrescrevia o resumo da página (rótulos separados).

### Validação
Backend: 404 passed. Desktop: 431 passed, 4 xfailed.

---

## [0.5.12] - 2026-11-19 — Verificação das chamadas da Tela Início

### Corrigido
- `PaginaInicial.recarregar()` não existia, então os KPIs não eram atualizados
  ao voltar ao Início (apesar do código chamar o método). Agora recarrega o
  resumo ao navegar de volta, com teste de regressão.

### Verificado
- Paths, query `dias`, envelope e todas as chaves do dashboard conferem com
  `DashboardResumoOut`; `/v1/licenca` e `/health` corretamente registrados;
  nenhuma chamada a rota inexistente.

---

## [0.5.11] - 2026-11-19 — Cliente avulso persistido em O.S./Orçamento (Fase 2)

### Novidades
- `cliente_nome_avulso` em `ordem_servico` (migration `a0b1c2d3e4f5`): é
  possível lançar O.S./orçamento sem cadastrar o cliente.
- Validação: informe `cliente_id` **ou** `cliente_nome_avulso` (nunca ambos).
- Conversão orçamento → O.S. preserva o nome avulso; filtro `q` de `GET /v1/os`
  encontra O.S. com cliente avulso.
- A Fase 1 (checkbox "Salvar como novo cliente") continua disponível — agora
  o operador escolhe entre cadastrar ou deixar como avulso.

### Banco de dados
- Migration `a0b1c2d3e4f5` aplicada no Neon em 19/11/2026.

---

## [0.5.10] - 2026-11-19 — Autocomplete de Cliente em O.S./Orçamento (Fase 1)

### Novidades
- Campo Cliente com busca remota (`GET /v1/clientes?q=`) e debounce 250 ms,
  descartando respostas obsoletas. Navegação por setas/Enter/Tab via dropdown
  nativo do `QComboBox`.
- Ao selecionar: preenche automaticamente **Telefone** (máscara adaptativa)
  e **E-mail**; desmarca "Salvar como novo cliente".
- Sem correspondência: estado visual explícito e checkbox sugerido; no `F10`
  o cliente é criado via `POST /v1/clientes` e o `id` entra no payload da O.S.

### Nota
Sem mudança de contrato de API / migration. Cliente avulso persistido (Fase 2)
fica para uma próxima versão.

---

## [0.5.9] - 2026-11-18 — Matriz de resolução 1024x768 / 1366x768

### Corrigido
- **Dimensão mínima da janela principal agora é 1024x768** (antes 760x560).
- Redimensionamento validado na matriz: em **1366x768** a sidebar fica
  expandida com rótulos completos; em **1024x768** (mínimo) a sidebar colapsa
  e os indicadores secundários são elididos automaticamente.
- Testes parametrizados para as duas resoluções em todas as telas principais.

---

## [0.5.8] - 2026-11-18 — Verificação dos endpoints e tela de transferências

### Novidades
- Aba **Transferências** em Estoque: enviar, confirmar recebimento e cancelar,
  com recarga automática após cada operação.

### Verificação
- 173 rotas do backend × 90 chamadas do desktop: todas correspondem.
- Teste ponta a ponta cobre cadastro → variação → SKU → venda → caixa →
  transferência → listagens.
- 395 testes backend, 416 desktop.

---

## [0.5.7] - 2026-11-18 — Variações de produto e baixa otimista de estoque

### Novidades
- **Matriz de produtos**: produto pai + variantes filhas com **SKU único**,
  uuid global, atributos (tamanho/marca/cor) e estoque próprio. Botão
  *Gerar variações* na tela de Produtos; leitura direta por SKU no PDV.
- **Transferência entre filiais** em dois passos (`enviada` → `recebida`):
  saída na origem, entrada no destino apenas após confirmação; cancelamento
  estorna a origem.
- **Inventário rotativo**: ajuste exige motivo (perda/quebra/acerto/contagem).

### Corrigido
- **Baixa de estoque à prova de falhas**: `UPDATE ... WHERE saldo >= qtd`
  substituiu a verificação em Python — concorrência entre estações nunca
  gera saldo negativo; 409 com mensagem clara no PDV (status preservado).

### Banco de dados
- Migration `f9a0b1c2d3e4`: colunas de SKU/uuid/atributos em `produto`,
  tabela `transferencia_estoque` e novos valores de `origem_mov`.

---

## [0.5.6] - 2026-11-18 — Atualização automática entre endpoints

### Corrigido
- **Cache de catálogos com assinantes**: invalidar um cadastro (categoria,
  produto, serviço, cliente, funcionário) agora recarrega automaticamente
  todas as telas abertas — antes só aparecia após novo login.
- **Recarga ao trocar de tela**: listagens e KPIs do Início voltam a ser
  atualizados ao navegar, em background.
- **Caixa sincronizado**: finalizar ou cancelar venda atualiza o estado do
  caixa na tela; a tela Caixa recarrega ao voltar de outro módulo.
- **Soft delete gera evento de sync**: desativar cadastro propaga a mudança
  para matriz/filiais (antes apenas criar/editar emitiam evento).

---

## [0.5.5] - 2026-11-18 — Correção crítica do Sync Agent

### Corrigido
- **Sync Agent não enviava eventos ao Neon**: `SET LOCAL app.filial_id = %s`
  gerava `syntax error at or near $1` no psycopg3, e múltiplos comandos numa
  `execute()` parametrizada eram rejeitados. Trocado por
  `set_config('app.filial_id', %s, true)` em `execute()` separada. O bug passou
  despercebido nos testes com psycopg mockado; novos testes executam o SQL em
  um Postgres real (envio → trigger de mestre → descida → relatório).

---

## [0.5.4] - 2026-11-17 — Plataforma PRD v3.3 e consolidação entre filiais

### Novidades
- **Configurações > Integrações** (Admin): API key/token e certificado de APIs
  de terceiros (emissor de nota fiscal, email, pagamento, genérica), com teste
  de conexão e auditoria. Segredos cifrados no cofre DPAPI — nunca em banco,
  log ou resposta (só máscara).
- **Fiscal via API de terceiro**: emissão/consulta/cancelamento de NFC-e/NF-e/
  NFS-e em gateway configurável; o PDV emite NFC-e após a venda quando pedido.
- **Filiais / multi-filial**: `instalacao_id` e papel MATRIZ/FILIAL vindos da
  licença; outbox `evento_sync` idempotente por `uuid`; Sync Agent envia ao
  Neon com RLS por filial e `ON CONFLICT`.
- **Estações** por servidor (limite `max_estacoes`, 409 na extra, remoção de
  inativa) e **Diagnóstico** da licença com *Copiar diagnóstico* sem segredos.
- **Backup**: local (`pg_dump -Fc`, rotação, manual) e espelho no Neon após
  aceite auditado do termo LGPD.
- **Consolidação**: mestres descem da matriz por versão, relatórios
  consolidados e fila de conflitos de clientes com desduplicação automática
  (renomeia/soft-delete — nunca apaga dados).
- **Instalador**: ao atualizar, encerra `PrintGestAPI.exe`/`PrintGest.exe`
  antes de copiar e **nunca apaga dados do cliente** (`.env`, cofres, dumps).

### Banco de dados
- Migrations aplicadas no startup: `a3b4c5d6e7f8`, `b4c5d6e7f8a9`,
  `c5d6e7f8a9b0`, `d7e8f9a0b1c2`. Consolidação no Neon:
  `backend/sql/consolidacao_neon.sql` e `consolidacao_leitura.sql`.

### Validação
- 385 testes backend, 414 desktop, regra do instalador validada por script.

---

## [0.4.7] - 2026-11-08 — Credencial Neon rotacionada

### Corrigido
- **Credencial do Neon Database rotacionada** (resposta à exposição no histórico
  público — purga do histórico já aplicada). Os arquivos de ambiente
  (`backend/.env`, `backend/.env.neon`, `installer/env.instalacao*`) apontam
  para a nova credencial, com a URL corrigida para o formato SQLAlchemy
  (`postgresql+psycopg://user:senha@host/neondb?sslmode=require`).
- Instalações novas com este pacote conectam ao Neon com a credencial atual.

### Segurança
- Purga do histórico do git: `backend/.env.neon` e `installer/env.instalacao.neon`
  removidos de todos os commits (git-filter-repo + force push), verificado por
  busca de conteúdo dos segredos em todo o histórico público.
- `api_host` default do Local API Service agora é `127.0.0.1` (antes `0.0.0.0`).

--- - 2026-11-08 — Reinserção de licença no modo leitura

### Adicionado
- **Inserir nova licença pelo modo leitura:** quando a licença está revogada
  ou expirada, a tela de modo leitura passa a oferecer o botão
  "Inserir nova licença" (F2), que abre a tela de ativação com a sessão
  vigente. Antes o operador ficava preso no modo leitura — a única saída era
  o script de suporte `limpar_licenca.py`.
  Em licenças revogadas, o botão novo recebe o destaque primário ("Tentar
  Renovar" fica secundário) e o diagnóstico explica que renovar não recupera
  licença revogada — é preciso emitir uma licença nova no RedGest.

### Interno
- `ModoLeituraWindow` ganha o sinal `reativar`; o roteador conecta à
  `AtivacaoWindow` (Contratos B e C) e, concluída a ativação, segue ao
  dashboard normal.
- 4 testes novos (`test_modoleitura.py`, `test_main.py`).

## [0.4.5] - 2026-11-04 — Senha de fábrica do admin e suporte Neon

### Alterado
- **Primeiro acesso do admin desligado por padrão** (`admin_inicial_primeiro_acesso=false`):
  instalações novas nascem com o usuário `admin` na senha de fábrica (`admin123`),
  sem a etapa "Primeiro acesso". O operador deve trocar a senha no primeiro login.
  O instalador (`env.instalacao.neon`) e o LEIA-ME do pacote foram alinhados.

### Adicionado
- **`scripts/reset_senha_admin.py`:** reset de senha de suporte (admin ou outro
  login) com dry-run por padrão, destrave de bloqueio, revogação de sessões e
  guarda P17 contra a senha de fábrica fora de dev/local/test.
- **`scripts/configurar_auth_neon.py`:** prepara o processo de autenticação no
  banco Neon — migrations, bootstrap (empresa/filial/admin) e validação do
  estado do admin, sem imprimir credenciais.

---

## [0.3.4] - 2026-11-01 · Melhorias de sessão e estabilidade

### Novos Recursos
- **Timeout de sessão:** sessão expira após 8 horas de inatividade
- **Validação de integridade:** hash SHA-256 protege contra alterações na sessão
- **Melhor tratamento de WinError 10061:** sessão salva aguarda daemon estar pronto antes de conectar

### Corrigido
- WinError 10061: sessão persistente aguarda verificação de saúde do daemon antes de restaurar conexão

---

## [0.3.3] - 2026-11-01 · Sessão persistente e maximização

### Novos Recursos
- **Sessão persistente:** sessão do usuário não expira entre reinicializações do computador
  - Token e dados de usuário são salvos localmente após login
  - Sessão é limpa automaticamente quando o usuário clica em "Sair"
- **Janelas maximizadas:** todas as janelas abrem maximizadas, respeitando a barra do Windows automaticamente

### Novos Recursos
- **Sistema de notificação de atualização (M3 §3.11):** widget `NotificacaoAtualizacao`
  com aparência não bloqueante, visível e acessível. Endpoint `POST /v1/atualizacao/verificar`
  no backend e método `api.verificar_atualizacao()` no cliente desktop.
- **Auto-assinatura gratuita:** script `scripts/empacotar_autosign.ps1` para gerar certificado
  auto-assinado e empacotar com assinatura digital. Útil para testes internos, mas
  o SmartScreen ainda pode mostrar aviso (necessário certificado pago para eliminação completa).
- **Helper methods para estados visuais:** novos helpers em `widgets.py`:
  `estado_sucesso()`, `estado_erro()`, `estado_atencao()`, `estado_muted()`,
  `estado_ghost()`, `estado_secundario()`, `estado_primario()`, `aplicar_estado()`.
- **Sessão persistente:** sessão do usuário não expira entre reinicializações do computador
  (salva token localmente); sessão é limpa automaticamente quando o usuário clica em "Sair".
- **Janelas maximizadas:** todas as janelas abrem maximizadas, respeitando a barra do Windows
  automaticamente.

### Refatoração
- **Helpers de UI:** substituição completa de `setProperty("role", ...)` por helpers padronizados em 11 arquivos:
  - `desktop/printgest/ui/tela_principal.py` (22 ocorrências)
  - `desktop/printgest/ui/login.py`, `conexao.py`, `ativacao.py` (22 ocorrências totais)
  - `desktop/printgest/ui/grade_itens.py`, `venda_balcao.py` (14 ocorrências)
  - `desktop/printgest/ui/modulos/os.py`, `agendamento.py`, `projetos.py` (21 ocorrências)
  - `desktop/printgest/ui/modoleitura.py`, `paginador.py`, `kanban.py` (15 ocorrências)
  - `desktop/printgest/ui/widgets/atualizacao.py` (1 ocorrência)
- Padronização total de estados visuais para consistência e manutenibilidade
- **Estado:** 84 ocorrências substituídas em 100% dos arquivos aplicáveis

### Adicionado
- **M3 §3.10 — repetir pedido e refação:** endpoints `POST /v1/os/{id}/repetir` e `POST /v1/os/{id}/refacao` com integração de status de OS. Repetir duplica itens e arte aprovada (preços calculados do catálogo). Refação cria OS filha com campos `refacao_motivo`, `refacao_responsavel_id`, `refacao_custo`, `refacao_erro` (Grafica ou Cliente). Tabelas `arte_versao`, `arte_aprovacao`, `link_publico` (migração `b0c1d2e3f4a5`, aditiva e reversível). NFR de arquivos: extensões executáveis bloqueadas (`.exe`, `.bat`, `.dll`, `.js`…), máximo 50 MB, arquivo vazio rejeitado, hash SHA-256 gravado para integridade. 

### Corrigido
- **M3 — backend de arte, prova e aprovação (PRD v3.0 §3.5):** upload de arte com **versionamento** (v1, v2… por O.S., auto-incremento), **decisão do cliente** (`aprovada`/`ajuste` com comentários obrigatórios — registra data, hora e IP), **estados derivados** (`sem_arte` → `aguardando_aprovacao` → `aprovada`/`ajuste_solicitado`) e **link público** com token aleatório e expiração (uso único; o relay hospedado da decisão D-03 resolve o token no futuro). Tabelas `arte_versao`, `arte_aprovacao`, `link_publico` (migração `b0c1d2e3f4a5`, aditiva e reversível). NFR de arquivos: extensões executáveis bloqueadas (`.exe`, `.bat`, `.dll`, `.js`…), máximo 50 MB, arquivo vazio rejeitado, hash SHA-256 gravado para integridade. A **tela desktop** do módulo vem na v0.4.0. Backend 329 passed (+12).

### Novos Recursos
- **M3 §3.10 — repetir pedido e refação:** endpoints `POST /v1/os/{id}/repetir` e `POST /v1/os/{id}/refacao` com integração de status de OS. Repetir duplica itens e arte aprovada (preços calculados do catálogo). Refação cria OS filha com campos `refacao_motivo`, `refacao_responsavel_id`, `refacao_custo`, `refacao_erro` (Grafica ou Cliente).
- **Primeiro acesso funcionário:** campo `login` em `FuncionarioCreate` (fornecido pelo admin), flag `primeiro_acesso` em `Usuario`, endpoint `POST /auth/primeiro-acesso` para configuração de senha na primeira visita.
- **Desktop — rodapé com IP do servidor:** o rodapé agora exibe o IP do servidor extraído de `base_url`, facilitando identificação em redes locais sem IP dedicado.

### Corrigido
- **Paginador das telas de listagem (›| desalinhado na última página parcial):** o clamp usava `total − lote`, que só vale para página cheia — com 120 registros e lote 50, "última página" saltava para offset 70 (desalinhado) em vez de 100: a grade mostrava as linhas 71–120 rotuladas "Pág 2 de 3" e a navegação ‹/› seguinte andava de 20 em 20. O offset agora é contido à última posição válida e **alinhado ao múltiplo do lote**. Encontrado pela navegação sistemática exigida na validação de listagem/paginação.
- **Dependência do upload de arte:** `python-multipart` pinado em `requirements.txt` — sem ele, qualquer instalação limpa **não sobe** o serviço (o FastAPI falha no import das rotas com `File`). O pacote já existia no venv de dev; faltava o registro da dependência.

### Testes
- **Fumaça sistemática contra o servidor real** (`backend/scripts_fumaca.py`, **134 verificações** verdes em `:8000`): auth (401 sem/com token inválido), CRUD + busca + **paginação** (limit/offset/meta.total) de todos os cadastros, ciclo do caixa (abrir → suprimento → sangria → extrato → fechar; **venda bloqueada 409 com caixa fechado**), estorno de venda **restaurando estoque**, 409 de estoque insuficiente e cliente inexistente, O.S. (status, converter, 400 na re-conversão), cotações (lançar → selecionar → **snapshot VF/CP/VO** → estado `cotado`), **VF omitido para Operador** (§3.2.3) e 403 em config/precificação, terceirizado (auto-criado → receber → conferir), arte (upload v1 → `.exe` bloqueado → ajuste → reenvio v2 → aprovação → estados → link → 404), quadro de projetos (listas, cartões com controle otimista de versão, mover, comentários, checklists, etiquetas, atividade). **M2 e M4 validados em campo**.
- **Desktop:** 8 testes de Agendamento promovidos de `xfail` (a refatoração síncrona do `rodar` resolveu a limitação offscreen; 4 genuínos seguem marcados) e **7 testes novos de paginação** (`test_paginador.py`: primeira página 50 de 120, › busca offset 50 e troca as linhas, ›| parcial desabilita ›, |‹ volta, ‹ na primeira não dispara, estados do widget e sinal `mudou`). Desktop **371 passed** (antes 356).
- Runtime desversionado: `backend/uploads/` (arquivos de arte são dado de runtime, apontado por `arte_versao.caminho`) sai do git e entra no `.gitignore`.

---

## [0.3.0] - 2026-10-27 · PRD v3.0 — M0 (planos e caixa) + M1 (motor de precificação e orçamento com fornecedor)

### Adicionado
- **M1 — tela desktop do orçamento com item de fornecedor (PRD v3.0 §3.2.2):** `GradeItens` ganha **coluna "Tipo"** ("Próprio" / "Fornecedor • Aguardando" / "Fornecedor • Cotado") + checkbox **"Fornecedor"** na barra de edição; `item_selecionado` expõe os dados internos. `PaginaOrcamento` ganha botão **"Cotações" (F10)** que abre o `DialogoCotacoes` — QDialog completo com **comparativo em tabela** (VF/prazo/validade por linha, ✓ na selecionada), **formulário de lançamento** (fornecedor combo, VF, prazo, validade, observações, "Selecionar esta cotação"), botão **"Selecionar marcada"** para a linha da tabela, e bloco de cálculo **VF/CP/VO** (para Operador, VF mostra "(restrito)" — a API omite, não oculta). Api do desktop: `listar_cotacoes`, `lancar_cotacao`, `selecionar_cotacao`. Desktop 356 passed (+14).

### Documentação
- **Análise do PRD v3.0** (`docs/analise_prd_v3.md`): verificação das alegações de existência contra o código (caixa/contas/pedido_compra existem; gating por plano **não** existe — dependência RedGest a incluir no M0), validação da matemática VF→CP→VO com `ROUND_HALF_UP` (exemplos do PRD fecham exato; "VF × 2,438" diverge em borda e passa a "≈"), mapeamento `orcamento_item`→`ordem_servico_item`, saneamento `Mapped[float]`, 409 em orçamento/OS, recomendações D-01..D-05/Q-01..Q-04 e lente de design para as telas novas.
- **Decisões do PRD v3.0 registradas (26/10/2026)**: **Q-01 = markup** ("VF + 130% é custo; custo + 6% é markup" — `VO = CP × 1,06`; alternativa `CP ÷ 0,94` descartada; parâmetro renomeado para `markup_orcamento_pct`), **Q-04 = sobrescrita no M2**, **D-03 = relay com token de uso único no M3**. PRD atualizado nas seções 3.2.1, 3.5, 5, 8.3 e 9.

### Adicionado
- **M1 — aprovação gera pedido de compra em rascunho (PRD v3.0 §3.2.2 item 7):** ao aprovar o orçamento (converter em OS), cada fornecedor com cotação selecionada recebe um `pedido_compra` **ABERTO/rascunho** ligado à OS (`os_origem_id`), com o **VF cotado** no item (nunca vai ao cliente); a cotação recebe `pedido_item_id` (recebimento fecha o ciclo em §3.7). Itens da OS nova copiam `tipo` e `snapshot_preco`; `estado_cotacao` deriva do snapshot (as cotações ficam no orçamento para auditoria). **Bloqueio**: aprovar com item de fornecedor sem cotação selecionada responde `409` com orientação. `pedido_compra_item.produto_id` nullable (serviço terceirizado não é produto do catálogo; migração `e7f8a9b0c1d2`, aditiva e reversível). Backend 307 passed (+3).
- **M1 — item de fornecedor e cotações na OS/Orçamento (PRD v3.0 §3.2.2/§3.2.3):** `ordem_servico_item` ganha `tipo` (`proprio` | `fornecedor`) e `snapshot_preco` (JSONB); nova tabela `os_item_cotacao` (VF, validade, prazo, observações, **uma** selecionada por item — índice único parcial; migração `d6e7f8a9b0c1`, aditiva/reversível). Fluxo: item terceirizado nasce **"Aguardando cotação"** (valor 0); Gerente/Admin lança cotações (`POST /v1/os/{id}/itens/{id}/cotacoes`); selecionar (`PUT .../selecionar`) assume o **VO calculado** como valor do item, grava o **snapshot** (VF, percentuais, CP, VO) e reprocessa os totais da OS. Comparativo interno (`GET`): VF/prazo/validade. **Confidencialidade §3.2.3**: `ver_custo_terceiro` = Admin/Gerente — as respostas para Operador **omitem** `vf` e o snapshot (chave nem existe), cotação/ajuste exigem nível ≥ Gerente (Caixa nem entra no router de OS). Estados derivados `aguardando`/`cotado` em `OsItemOut.estado_cotacao`. Backend 304 passed (+5).
- **M1 — motor de precificação, núcleo (PRD v3.0 §3.2.1):** `app/services/precificacao.py` com a regra VF→CP→VO decidida (Q-01: markup) — `CP = VF × 2,30`, `VO = CP × 1,06`, `ROUND_HALF_UP` explícito (o padrão *banker's* do Decimal daria 200,90 no caso canônico 87,35), **fórmula normativa sequencial** (CP arredondado antes do VO; o atalho VF × 2,438 é ≈ e diverge em borda) e **snapshot** do item terceirizado (VF, percentuais, CP e VO como texto — mudar o parâmetro não altera itens já orçados). Parâmetros globais por filial em `preco_parametro` (migração `b5d6e7f8a9c0`, aditiva/reversível; defaults 130/6; registra quem/quando alterou) com endpoint **Admin** `GET/PUT /v1/config/precificacao` (permissão `alterar_parametros_precificacao`). Os exemplos do PRD viraram **casos fixos de teste** (100→230,00→243,80; 87,35→200,91→212,96; borda 0,05→0,13). Sobrescrita por fornecedor/serviço fica no M2 (Q-04).
- **M0 do PRD v3.0 (planos e caixa):** gating de módulos por plano no servidor (`app/services/gating.py`) — rota de módulo fora do `entitlements.modulos` responde `403 MODULO_BLOQUEADO`, com mapa rota→módulo (caixa e contas a receber simples do Essencial casadas antes do restante do financeiro do Profissional); `MODULOS_HABILITADOS` recalculado junto ao estado da licença, "ausente/malformado não libera nenhum módulo"; **módulos vindos do RedGest persistidos nos dois contratos** (payload autoritativo: sem a lista, nada libera; formatos aceitos no topo ou dentro de `entitlements`); flag `PRINTGEST_GATING_MODULOS` (padrão desligada — arma quando o RedGest emitir `modulos`, mesma lição da `api_key`). **PDV não opera com caixa fechado**: `POST /v1/vendas` responde `409 "Caixa fechado"` sem caixa aberto para o vendedor logado; o desktop mostra banner "Caixa fechado — abra o caixa" com botão que leva à tela de abertura e reconfere ao voltar para a venda. Saneamento pré-M1: as 31 colunas `Numeric` anotadas como `Mapped[float]` agora são `Mapped[Decimal]` (a anotação induzia float no motor de precificação do M1). Backend 299 passed (+52), desktop 342 passed (+3).
- **PDV (revisão UI/UX — Fase A, docs/revisao_pdv_design.md):** estado vazio orientando no lugar dos ~600 px em branco; coluna de desconto por item na grade (o contrato `VendaItemIn.desconto` agora aparece na UI); Total/Desc alinhados à direita; busca com placeholder curto e sem chip "Enter", **código de barras exato adiciona direto** e **vários candidatos abrem a lista navegável**; Finalizar desabilitado com 0 itens ("Adicione ao menos 1 item"); faixas cinza atrás de rótulos/checkboxes eliminadas (QCheckBox/QRadioButton transparentes no QSS global — fim da reincidência); seta de combo em SVG embutido (sem a barra escura nativa) e Vendedor com placeholder; bloco Subtotal/Desconto/**Total 28 px** colado à barra de ações; **"Falta R$ X"** em aviso quando o recebido não cobre; **fonte única resolvida na inicialização** (Inter → Segoe UI — o "fallback por widget" fazia o cabeçalho de tabela cair numa serifa) e placeholder no cinza secundário. Contraste medido (7 pares >= mínimo).
- **Desktop (ativação, revisão UI/UX):** tela redesenhada em coluna única de 560 px (docs/revisao_tela_ativacao.md). Botões com rótulo e altura >= 40 px (F10/Esc no próprio texto), textos sem corte (dois bugs de altura corrigidos: alinhamento por item desativando o `heightForWidth` do QLabel e layouts comprimindo labels multilinha — novo `EtiquetaQuebra` impõe a altura mínima real), formulário coerente com o contrato ativo (B = CNPJ + código com dígito verificador em linha; C = chave XXXX-XXXX-XXXX-XXXX), erro por campo junto do campo, progresso não interativo "Passo X de 3" com resumo e "Entrar", **cancelamento real da validação** (cliente `httpx` dedicado fechado em pleno voo + token de tentativa descarta respostas superadas), Esc com confirmação, diagnóstico automático do servidor local, jargão fora da superfície, garantia de 72 h em texto neutro e canal do código confirmado (e-mail + portal). Contraste medido (15 pares >= mínimo; tokens novos `acao` #0066CC e `borda-campo` #8E8E93). Tokens claro/escuro + mapeamento WPF em `docs/design_tokens.md`. Cliente de ativação com timeout de 95 s (PRD §4.3).
- **Desktop (marca):** identidade visual oficial do cliente aplicada — símbolo "mira" nas telas de Ativação e Conexão, `printgest.ico` no `PrintGest.exe`, no `PrintGestAPI.exe`, no instalador e na taskbar; logotipos horizontal/mono/negativo em `ui/assets` para uso futuro; `.ico` regenerável por `desktop/tools/gerar_ico.py` (Pillow, só build).
- **Desktop (modo Estação):** tela **Conectar ao servidor** (`ui/conexao.py`, D6/P5) ativada por `PRINTGEST_API_URL` — endereço normalizado + teste + Conectar (F10), sem gate de serial (a licença pertence ao servidor), endereço persistido em QSettings e reutilizado. Painel "Detalhes técnicos" com expansão animada de 160 ms respeitando a preferência do Windows de reduzir animações.
- **Instalador (Estação):** `scripts\empacotar.ps1 -Modo estacao` gera `PrintGest-Setup-<versão>Estacao.exe` — apenas o desktop; o assistente pergunta o endereço do servidor e grava `.env` ao lado do exe (lido pelo `main._carregar_env_do_executavel`). Instalações de Servidor e Estação convivem (AppIds/pastas distintos).
- **Empacotamento/instalador:** pipeline de build versionado em `scripts/empacotar.ps1` + `installer/` (specs PyInstaller do backend e do desktop, script Inno Setup). Gera o `PrintGest-Setup-<versão>.exe` — instalação por usuário (sem UAC) com **desinstalador** que encerra o daemon, para o PostgreSQL embarcado e remove o cluster local. O `.env` da instalação vem de `installer/env.instalacao(.example)` — **não** do `backend\.env` de dev — e por padrão **não embute `api_key`** (Contrato B não usa; para Contrato C o build exige a chave preenchida no arquivo local, fora do git). Assinatura digital opcional via `-Assinar` (thumbprint ou `.pfx` + `signtool`, com carimbo de tempo). Arquitetura e operação documentadas em `docs/empacotamento.md`.
- **Backend (PostgreSQL embarcado):** `app/core/postgres_embarcado.py` prepara o cluster na primeira execução da instalação (initdb → pg_ctl start → CREATE DATABASE), ativado por `PRINTGEST_PG_EMBARCADO=true`. Host/porta/usuário/banco vêm do próprio `PRINTGEST_DATABASE_URL`.
- **Backend (exe congelado):** migrations Alembic passam a rodar pela API Python quando congelado (`sys._MEIPASS` resolve `alembic.ini`/`alembic/` do bundle) — o subprocesso `python -m alembic` só existe em dev.
- **Backend (entry point):** `run_server.py` carrega o `.env` ao lado do executável, anexa log em `logs/printgest-api.log` e serve o uvicorn sem reload.
- **Desktop (daemon):** `printgest/core/daemon.py` sobe o `PrintGestAPI.exe` instalado quando o `/health` não responde, com diálogo de espera na primeira execução (initdb); em dev nada muda.
- **Licenciamento:** suporte ao Contrato B v4.0 (RedGest `/api/v1/licencas/`) atrás da flag `PRINTGEST_REDGEST_CONTRATO=b`. Ativação por CNPJ + código, credenciais `client_id`/`client_secret` no cofre local, estado derivado com tolerância de 72 h. Contrato C permanece como padrão.
- **Desktop (ativação):** formulário dinâmico conforme o contrato retornado por `GET /v1/licenca` (CNPJ + código para Contrato B).
- **Desktop (instalação):** a tela de serial passa a ser o **gate de instalação**, exibida **antes do login** quando não há licença local. Depois de ativada, a licença fica gravada no Local API Service e o login abre direto o sistema; a tela só reaparece se a instalação for refeita (licença ausente). `scripts/limpar_licenca.py --sim` reproduz esse estado para teste; `desktop/tools/render_ativacao.py` gera a prévia visual.
- **Desktop (Dashboard):** revisão de design da Tela Inicial (Apple HIG + UI/UX Pro Max). Contraste do verde corrigido de 4,40:1 para 6,16:1 sobre branco; hierarquia de CTA (um primário + secundários); estado vazio com ação de recuperação em Entregas e Faturamento; séries do gráfico distinguíveis sem depender de cor, com legenda e valor exato; nomes acessíveis nos KPI, lista e barras. Registro em `docs/revisao_dashboard_design.md`.
- **Módulo Projetos (Quadro Kanban) — Fase 1 (Núcleo), backend.** Namespace novo
  `/v1/projetos`, **aditivo**: `/v1/os` e o quadro atual de Projetos seguem
  intactos. Quadro por filial com listas configuráveis e cartões, membros,
  movimentação **atômica** com ordenação fracionária (com rebalanceamento) e
  controle **otimista** de versão (409).
- Visibilidade **PV1–PV5 no servidor**: cartão sem membros é da equipe; com
  membros, restringe a membros + Admin/Gerente (cartão invisível → 404);
  contagens por lista respeitam a visibilidade do consultante.
- Migração `e7c1d4a2b9f6` (reversível): cria `quadro`, `quadro_lista`, `cartao`,
  `cartao_membro` e os enums `tipo_lista`/`origem_membro`.
- 20 testes novos em `backend/tests/test_projetos.py` (semente, CRUD de listas,
  cartões, mover/rebalancear, 409, PV1–PV5, RBAC, limpeza de campos com `null`,
  não-regressão). Backend: **142 testes** verdes.
- **Módulo Projetos — Fase 1 (Núcleo), tela do desktop.** A página *Projetos*
  passa a consumir `/v1/projetos`: colunas são as listas do servidor, cartões são
  a unidade (não mais "1 projeto = 1 O.S."), arrastar-e-soltar e menu "Mover para"
  gravam via `PATCH /cartoes/{id}/mover` (índice + versão), ficha do cartão
  (título, descrição, datas, lembrete, responsável, concluído, arquivar/restaurar
  e membros) e gestão de listas para gestores (Admin/Gerente; exclusão só Admin).
- `QuadroKanban.definir_colunas()` reconstrói as colunas a partir do servidor e o
  soltar passa a informar o **índice** de inserção (novo 3º argumento de `movido`,
  calculado pela metade do cartão), habilitando reordenação dentro da lista.
- 25 testes em `desktop/tests/test_projetos.py` cobrindo o quadro, a busca, a
  movimentação (índice/versão), o modo leitura, o RBAC de estrutura e os diálogos
  de cartão e de listas. Desktop: **240 testes** verdes.
- **Módulo Projetos — Fase 2 (cartão rico), modelo de dados.** Migração
  `f2a3b4c5d6e7` (reversível) cria `etiqueta`, `cartao_etiqueta`,
  `cartao_checklist`, `cartao_checklist_item`, `cartao_comentario` e
  `cartao_atividade`. Aditivo: nenhuma tabela existente muda (etiquetas por
  filial, checklists com itens, comentários em 1 nível e log append-only).
- **Módulo Projetos — Fase 2 (cartão rico), backend.** Sob `/v1/projetos`:
  catálogo de etiquetas por filial (RBAC de estrutura — Admin/Gerente criam,
  editam e excluem; Operador lê) e aplicar/remover na ficha do cartão
  (idempotente); checklists com itens (checkbox, responsável, data e ordenação
  fracionária) e progresso exposto no cartão (`checklist_total`/
  `checklist_concluidos`); comentários com resposta em **1 nível** (a segunda
  camada é recusada), edição pelo autor e **soft-delete** (autor ou gestor, a
  linha fica para não quebrar as respostas); e log de atividade **append-only**
  alimentado por todas as escritas (`criado`, `atualizado`, `movido`,
  `arquivado`, `membro_add`, `etiqueta_add`, `checklist_criado`,
  `item_concluido`, `comentario`, ...), consultável em
  `GET /cartoes/{id}/atividade`. Nenhuma dessas escritas incrementa `versao` —
  a versão otimista guarda título/descrição/datas, mover, arquivar e atribuir.
- 17 testes novos em `backend/tests/test_projetos_fase2.py` (RBAC de etiquetas,
  etiquetas no cartão, checklists/itens/progresso, reordenação, 404 de
  isolamento, comentários em 1 nível, autoria, soft-delete e moderação, log de
  atividade, RBAC do Caixa e bloqueio de escrita no modo leitura). Backend:
  **167 testes** verdes.
- **Licença por chave de produto (RedGest Contrato C).** A ativação deixa de
  trocar CNPJ + código por um JWT e passa a validar **online** a **chave de
  produto** (`XXXX-XXXX-XXXX-XXXX`) em `POST /api/v1/licencas-software/validar/`,
  autenticando por HMAC-SHA256 do `Sistema.api_key` (`X-RedGest-Signature` /
  `-Nonce`/`-Timestamp`). A licença local guarda `chave_ativacao`,
  `maquina_fingerprint` (SHA-256), `expira_em`, `limite_ativacoes` e
  `ativacoes_realizadas`; `expira_em` nulo = vitalícia. Não há mais JWT nem
  renovação antecipada: o RedGest é reconsultado a cada
  `licenca_revalidar_a_cada_segundos` (default 6 h) e é essa revalidação que
  detecta revogação, bloqueio e expiração.
- **Resiliência à indisponibilidade do RedGest.** Erro de rede na ativação/
  revalidação vira `503` (antes `500`); timeout de contato configurável
  (`licenca_timeout_segundos`, 90 s) e backoff progressivo no loop
  (`licenca_backoff_segundos`, 60/300/900 s). A licença ganha estados derivados
  (`ativa`/`tolerancia`/`leitura`/`revogada`/`nao_ativada`) e janela de tolerância
  offline de 72 h (`licenca_tolerancia_horas`), contada da vigência (`expira_em`):
  enquanto o RedGest estiver fora, o sistema **continua escrevendo**. Sem
  `PRINTGEST_REDGEST_API_KEY` a ativação responde `502` antes de qualquer chamada
  de rede.
- Migração `a1b2c3d4e5f6` (aditiva e reversível) acrescenta as colunas da chave de
  produto (`chave_ativacao`, `maquina_fingerprint`, `expira_em`,
  `limite_ativacoes`, `ativacoes_realizadas`) e afrouxa `cnpj`/`codigo_licenca`,
  além de manter `tolerancia_expira_em`/`ultima_tentativa_em`/`ultimo_erro`.
- Testes reescritos em `backend/tests/test_licenciamento.py` (o mock confere
  assinatura HMAC, nonce, timestamp e bytes do corpo; ativação, revogação,
  bloqueio, limite, vitalícia, tolerância e diagnóstico). `scripts/redgest_stub.py`
  ganha o endpoint do Contrato C e o desktop passa a pedir apenas a chave de
  produto. Backend: **183 testes** verdes.
- **Conformidade com o documento de integração do RedGest (v1.0, 18/10/2026).**
  O `maquina_fingerprint` passa a ser o SHA-256 do JSON canônico (chaves
  ordenadas) de identificadores **estáveis** de hardware — `bios_uuid`,
  `placa_mae_serial`, `cpu_id` e `disco_serial` via CIM/PowerShell — em vez de
  hostname + MAC. Assim o fingerprint não muda ao renomear a máquina ou
  reinstalar o PrintGest (sem consumir `limite_ativacoes` à toa); campos
  ausentes/genéricos são omitidos e há fallback estável e override por
  `PRINTGEST_MAQUINA_FINGERPRINT`. Mapa completo de conformidade em
  `docs/licenciamento_online_first.md` §6/§7.
- **Conformidade com o documento de integração do RedGest — rodada 2
  (§4.2/§9.2/§9.4).** Três lacunas fechadas: (a) o serial passa a ser aceito
  **com ou sem hífens** (e com espaços) e **validado localmente** antes de
  qualquer chamada de rede; (b) o backoff de revalidação ganha **jitter** de
  ±20 %; (c) a `chave_ativacao` deixa de ficar em texto puro no banco e passa a
  ser gravada no **cofre do SO** (DPAPI de escopo de máquina) — novo
  `backend/app/core/cofre.py`, coluna `Text` e migração `b2c3d4e5f6a7`.
- **Cofre do SO para a chave de ativação** (doc §9.4). `PRINTGEST_COFRE=dpapi`
  (default) cifra o serial com `CRYPTPROTECT_LOCAL_MACHINE` no formato
  `dpapi:v1:<base64>`: protege o arquivo do banco (backup/dump) sem amarrar o
  segredo ao usuário que ativou (o Local API Service pode rodar como serviço).
  `PRINTGEST_COFRE=nenhum` desliga (dev/diagnóstico) e fora do Windows o módulo
  degrada para texto puro com aviso no log. Linhas antigas (texto puro) seguem
  legíveis; blob ilegível (banco restaurado em outra máquina) vira `nao_ativada`
  e a UI pede a reativação, em vez de mandar lixo ao RedGest. Nada de sensível
  (`chave_ativacao`, `api_key`, `nonce`, assinatura) vai para o log.
- 12 testes novos: formato do serial (com/sem hífens, espaços, inválido sem
  tocar na rede, `_parse_chave`), jitter dentro da faixa, chave cifrada no banco
  e revalidação com a chave em claro, cofre (`backend/tests/test_cofre.py`:
  roundtrip, texto puro legado, blob corrompido, cofre desligado). Backend:
  **195 testes** verdes.
- **Banner progressivo de tolerância (doc de integração §9.3 / etapa E5).** Em
  `estado="tolerancia"`, a Tela Principal mostra um banner **não bloqueante**
  (âmbar, acima do cabeçalho) com a mensagem "Sem conexão com o servidor de
  licenças. O PrintGest continuará funcionando normalmente até DD/MM/AAAA HH:MM",
  o **tempo restante** ("Restam 2 dias e 21 h") e uma barra com a fração da
  tolerância ainda disponível. O countdown é recomposto a cada minuto por um
  `QTimer` **sem chamada de rede** (a situação é reconsultada pelos 5 min já
  existentes) e o banner sai de cena sozinho quando a revalidação volta a
  `ativa` — nenhuma escrita é bloqueada. Se o daemon local parar de responder, o
  aviso **permanece** (desconhecimento não é licença nova). Desktop: **256
  testes** verdes.
- **Suíte de aceite da resiliência (etapa E6).** O "cold start" passa a ser
  exercitado com atraso **real** (`_RedGestReal`: um socket local que dorme antes
  de responder), provando que `licenca_timeout_segundos` está de fato ligado à
  requisição: lento mas dentro do timeout → `200` sem erro visível
  (`test_cold_start_lento_conclui_sem_erro_visivel`); acima do timeout → `503`,
  sem revogar a licença e com recuperação automática quando o RedGest volta
  (`test_cold_start_estoura_timeout_real_e_recupera`). O "rollover de token" do
  plano vira rollover de **vigência** — o Contrato C não tem token:
  `test_revalidacao_renova_a_vigencia_e_reativa` (a revalidação com `expira_em`
  novo tira a instalação de `tolerancia` e volta para `ativa`, recalculando a
  janela) e a licença vitalícia permanece vitalícia. Os 5 aceites da §0 de
  `docs/plano_resiliencia_licenca.md` ganham mapa para testes nomeados e o E6
  fica marcado como **concluído**. Backend: **200 testes** verdes.
- **Plano de migração para o RedGest v4.x (`/api/v1/licencas/`).** Novo
  `docs/migracao_redgest_v4.md`: o `/licencas-software/` (Contrato C) é
  depreciado — passa a responder `Deprecation: true`,
  `Sunset: Mon, 01 Mar 2027` e `Link: .../licencas/; rel="successor-version"` —
  e o sucessor do PrintGest é o **Contrato B v4.0** na estratégia
  `hardware_bound` (ativação por `cnpj` + `codigo_licenca`, credencial
  `client_id`/`client_secret`, JWT RS256 com verificação local e
  `grace_deadline` de 72 h). O documento detalha o que muda em relação ao
  contrato atual, os pré-requisitos do lado RedGest (que **bloqueiam** a
  migração), o trabalho previsto no PrintGest, as fases de corte (M0–M4) e os
  riscos. `docs/licenciamento_online_first.md` §5/§7 apontam para o plano; nada
  do contrato atual muda enquanto o adapter existir.

### Corrigido

- **Top bar / unidade semeada:** a primeira unidade do bootstrap chamava-se "Filial Matriz" — contraditório (ou a unidade é a matriz, ou é uma filial). Semeia e exibe **"Matriz"**; migração de dados `c4d5e6f7a8b9` (reversível) renomeia a unidade nos bancos já criados; tooltip da top bar explica ("Unidade em uso (matriz ou filial)").
- `PATCH /v1/projetos/cartoes/{id}`: enviar `null` explicitamente agora **limpa** o
  campo (datas, descrição, lembrete) — antes o `null` era ignorado e não havia
  como remover um prazo pela interface.
- Licença: `429` e `5xx` do RedGest deixam de cair em `502 "Resposta inesperada"`
  e passam a ser tratados como indisponibilidade transitória (`503` com backoff,
  `ultimo_erro` registrado) — sem revogar a licença.
- Licença: a recusa reportada dentro de um `200 {valido: false}` (formato previsto
  no manual de integração §8.2) passa a ser tratada — revogação/bloqueio/
  expiração → `423`, chave não reconhecida → `400`, limite → `409` — em vez de
  ser aceita como ativação bem-sucedida.
- Licença: serial digitado sem hífens (ou com espaços/caixa baixa) ia cru para o
  RedGest e voltava `400` de chave inválida, gastando tentativa da cota; agora é
  normalizado para `XXXX-XXXX-XXXX-XXXX` antes do envio e o formato é validado
  **localmente** (`_parse_chave`) — chave truncada responde `400` sem nenhuma
  requisição.

### Alterado

- Licença: o backoff de revalidação passa a 1/5/15/60 min
  (`licenca_backoff_segundos=60,300,900,3600`), saturando no último passo e
  recebendo **jitter** de ±20 % (`licenca_backoff_jitter_percentual`, doc §9.2;
  `0` desliga).

### Alterado

- A antiga `PaginaProjetos` (quadro sobre `/v1/os`, em
  `ui/modulos/os.py`) foi substituída pela nova `ui/modulos/projetos.py`. A
  `PaginaOS`/`PaginaOrcamento` permanecem intactas para os itens internos
  `os`/`orcamento`.
- Tela de **Ativação** deixa de pedir CNPJ + código e passa a pedir apenas a
  **chave de produto** (formatação automática `XXXX-XXXX-XXXX-XXXX`); o diálogo de
  situação mostra chave, plano, estações (limite/em uso) e vigência em vez de
  CNPJ/`token_expira_em`.
- Indicador de licença na tela principal passa a refletir o `estado` (tolerância =
  alerta; revogação/leitura = erro) e se atualiza a cada 5 min; a tela de **Modo
  Leitura** distingue *revogação* de *tolerância esgotada* e mostra a última
  tentativa/erro. Desktop: **247 testes** verdes (+4 xfail, 8 xpass).

### Documentação

- `docs/revisao_projetos_kanban.md`: escopo da Fase 1, decisões tomadas e
  pendências (Fases 2–4).
- `docs/revisao_projetos_fase2.md`: escopo e decisões da Fase 2 (cartão rico:
  etiquetas, checklists, comentários e atividade).
- `docs/plano_resiliencia_licenca.md`: plano das etapas E0–E6 da resiliência da
  licença (E0–E2/E5 **concluídas**; E3/E4 canceladas pelo Contrato C; E6 parcial).
- `docs/licenciamento_online_first.md`: decisões do licenciamento online-first
  vigente (chave de produto, tolerância de 72 h, cadências e estados), o
  algoritmo do `maquina_fingerprint` (§6), o mapa de conformidade com o
  documento de integração do RedGest (§7) e o cofre do SO para a chave (§8).
- `backend/.env.example`: `PRINTGEST_COFRE` e
  `PRINTGEST_LICENCA_BACKOFF_JITTER_PERCENTUAL`.
- `docs/prd_2.0.md` §3: reescrito para o Contrato C (chave de produto validada
  online); tolerância de 72 h, timeout de 90 s com backoff e a regra de que a
  indisponibilidade **não** revoga a licença.

---

## [0.2.2] — 2026-10-16 · `7b9ed50`

### Adicionado

- Camada de movimento (`desktop/printgest/ui/animacao.py`): *springs* aproximados
  por curvas de easing, animações interrompíveis (partem do valor atual),
  materialização por fade e pixmap elevado para arraste. Respeita
  *reduced-motion* e a plataforma `offscreen` (mantém os testes determinísticos).

### Alterado

- **UI adaptada ao Apple Design:** paleta de sistema (janela clara), tipografia
  óptica, cantos contínuos, selos em pílula e estilos para controles que antes
  caíam no visual nativo do Windows (`QMenu`, `QToolTip`, `QCheckBox`,
  `QRadioButton`, `QDialog`/`QMessageBox`).
- Barra lateral colapsa com largura animada; páginas materializam com fade curto.
- Kanban: cartão arrastado vira pixmap com sombra e o *hot spot* respeita onde o
  usuário agarrou; alvo de soltura em tinta de acento.

### Corrigido

- `test_produtos` travava por ordem de inicialização (`_nomes_cat` era lido antes
  de existir durante `super().__init__()`).
- `scripts/setup_postgres.ps1` agora aguarda `pg_isready` antes de consultar o
  banco, em vez de um `sleep` fixo.

### Notas

- Versão do produto alinhada para `0.2.2` no desktop (`__version__`) e no Local
  API Service (`config.version`).

---

## [0.2.1] — 2026-10-11 · `4589597`

- Agendamento: visões Calendário/Lista com CRUD síncrono (mockado em testes);
  `rodar` assíncrono registrado como limitação conhecida (`xfail`).

## [0.2.0] — 2026-10-11 · `6b16140`

- Release 0.2.0: módulos de Projetos (Quadro/Kanban e Lista), Financeiro, Fiscal
  e Configuração.

## [0.1.0] · `e94ae71`

- Primeira versão: base de cadastros (Clientes, Fornecedores, Produtos/Serviços)
  e correções 3.1/3.2.

---

## Correções de histórico de tags

- **2026-10-16 — `v0.2.0` reapontada.** A tag `v0.2.0` estava apontando para o
  commit do refactor de domínio (`e0e7a32`, de 15/10), que é **posterior** ao
  commit da `v0.2.1` (`4589597`, de 11/10) — a ordem cronológica entre as tags
  ficava invertida. A `v0.2.0` foi reapontada para o commit de release real
  (`6b16140`, "Release 0.2.0: Projetos, Financeiro, Fiscal e Configuração") e
  recriada como tag **anotada** (antes era leve), ficando consistente com as
  demais.

  Ordem resultante, verificada por ancestralidade:
  `v0.1.0 < v0.2.0 < v0.2.1 < v0.2.2`.

  > Se você já havia clonado antes desta data, rode
  > `git fetch --tags --force` para descartar a `v0.2.0` antiga localmente.
