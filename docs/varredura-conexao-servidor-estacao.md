# Varredura do processo de conexão — Servidor ↔ Estação

**Escopo:** fluxo ponta a ponta (instalação → boot → conexão → sessão → CRUD →
liberação de porta), endpoints, chamadas de API do desktop e liberação de porta.

**Data:** 2026-12-06
**Versão do app durante a varredura:** 0.6.0 → 0.6.1
**Método:** leitura do código + reprodução empírica (HTTP mockado, Postgres local,
`netstat`/`taskkill` reais) + verificação adversarial com o subagente
`verificador` (cujas objeções foram reproduzidas e corrigidas aqui).

> **Escopo de correção:** apenas achados de **baixo risco** (reversíveis, sem
> mudança de contrato de rede, sem operação destrutiva). Os itens de
> **produção/segurança** estão listados na seção 6 e **exigem decisão do
> usuário** — nada foi alterado neles.

> **Atualização de status (07–08/12/2026):** por autorização do usuário, a fila
> de correções segue a **ordem literal deste documento**. **F02, F04 e R10 foram
> corrigidos** em 07/12 (detalhes em `docs/analise_prd_v3.4.md`, §9). Em 08/12,
> a estratégia TLS foi aprovada (`docs/decisao-D-LAN-02.md`, Opção A) e **R11 foi
> corrigido por completo**: transporte, validação/pinning e distribuição de
> certificado/PIN pelo instalador (§10). A porta padrão passou para **8765** e
> **R12 está parcial** (regra privada no instalador; falta elevação no piloto).
> O piloto será em gráfica real com 4 PCs (1 servidor Win10 + 3 estações),
> internet intermitente — ver `docs/analise_prd_v3.4.md`, §11. Os demais
> achados seguem não corrigidos.

---

## 1. Mapa do fluxo ponta a ponta

### 1.1 Modo Servidor (uma máquina, atende estações da rede local)

```
┌─ Installador (Inno Setup) ────────────────────────────────────────┐
│  Wizard: "Servidor" ou "Estação"                                   │
│  → grava {app}\PrintGestAPI\.env  (Neon, REDGEST, API_HOST=127.0.0.1│
│            e PRINTGEST_ENV=local — empacotar.ps1:157-158)          │
│  → grava {app}\modo.txt / rede.txt (marcadores p/ update silencioso)│
└────────────────────────────────────────────────────────────────────┘
        │ arquivos
        ▼
┌─ {app}\PrintGest\PrintGest.exe (desktop) ────────────────────────┐
│  _carregar_env_do_executavel()   lê o .env do modo ESTAÇÃO         │
│  modo_estacao()?                 (PRINTGEST_API_URL ou _MODO_ESTACAO)
│      NÃO → _preparar_daemon(app)                                 │
│           daemon.garantir()      → sobe PrintGestAPI.exe          │
│           _aguardar_daemon_pronto()  (pulado no modo estação)    │
│           Api(base_url=None)     → http://127.0.0.1:{API_PORT}   │
└────────────────────────────────────────────────────────────────────┘
        │ HTTP (loopback)
        ▼
┌─ {app}\PrintGestAPI\PrintGestAPI.exe (daemon/uvicorn) ───────────┐
│  resolver_host(settings.api_host, modo_estacao)                  │
│      0.0.0.0  SOMENTE se PRINTGEST_API_HOST=0.0.0.0 explícito   │
│      senão     127.0.0.1 (fail-closed)                           │
│  lifespan(): validar_producao() → migrations → bootstrap → keepalive│
└────────────────────────────────────────────────────────────────────┘
        │ SQL (TLS, sslmode=require)
        ▼
   Neon Postgres (projeto compartilhado, multi-tenant por CNPJ)
```

> **Nota sobre o daemon:** ele é iniciado **desanexado**
> (`subprocess.DETACHED_PROCESS`, `desktop/printgest/core/daemon.py:122`) —
> sobrevive ao fechamento do desktop. Ver R09b.

### 1.2 Modo Estação (desktop apontando para o servidor de outra máquina)

```
┌─ Installador ─────────────────────────────────────────────────────┐
│  Wizard: "Estação" → pergunta o endereço do servidor              │
│  → grava {app}\PrintGest\.env com PRINTGEST_API_URL / _MODO_ESTACAO│
│  → NENHUMA credencial do backend vai para a estação                │
└────────────────────────────────────────────────────────────────────┘
        │
        ▼
┌─ Desktop ─────────────────────────────────────────────────────────┐
│  _carregar_env_do_executavel() → PRINTGEST_API_URL                │
│  modo_estacao() == True                                          │
│      → _iniciar_modo_estacao(app)                                 │
│      → ConexaoWindow (QSettings "servidor/endereco" tem           │
│        precedência sobre o .env — ver F04)                        │
│      → Api(base_url=endereco)                                     │
│      → _Roteador(api, estacao=True)                               │
│           pula a tela de serial/licença (a licença é do servidor) │
└────────────────────────────────────────────────────────────────────┘
        │ HTTP (rede local, sem TLS no fluxo empacotado — ver R11)
        ▼
   Servidor (0.0.0.0:8000) → Neon
```

### 1.3 Pontos de decisão do fluxo (com arquivo:linha)

| # | Ponto | Arquivo:linha |
|---|---|---|
| 1 | Carrega o `.env` do executável **antes** do `QApplication` | `desktop/printgest/main.py:458` |
| 2 | Decide o modo (estação × servidor) | `desktop/printgest/main.py:465` |
| 3 | Sobe/verifica o daemon | `desktop/printgest/main.py:468` |
| 4 | Cria o cliente HTTP com a URL resolvida | `desktop/printgest/main.py:470` |
| 5 | Modo estação: tela de conexão → `Api` → login | `desktop/printgest/main.py:486-503` |
| 6 | Sonda `/health` do daemon | `desktop/printgest/core/daemon.py:46` |
| 7 | Resolve a URL do probe conforme a porta | `desktop/printgest/core/daemon.py:33` (`url_saude`) |
| 8 | Resolve a URL base do cliente | `desktop/printgest/core/api.py:63` (`base_url_padrao`) |
| 9 | Resolve o host do uvicorn (fail-closed) | `backend/run_server.py:105` (`resolver_host`) |
| 10 | Valida defaults de produção | `backend/app/main.py:239` → `backend/app/core/config.py:159` |
| 11 | Encerra processos + aguarda a porta no update | `installer/PrintGest.iss:110` / `:217` / `:231` |
| 12 | Grava `PRINTGEST_API_HOST=0.0.0.0` se o operador pediu rede | `installer/PrintGest.iss:429` |

---

## 2. Tabela de endpoints (medida dinamicamente)

**Medição:** importação real do app (`app.main.app`) e enumeração de
`app.routes` — a fonte de verdade, não leitura por regex.

| Métrica | Valor |
|---|---|
| Operações `/v1` | **202** |
| — protegidas (exigem Bearer/RBAC) | **196** |
| — sem autenticação | **6** |
| Rotas `/v1` fora do total (`GET /health`) | **1** |
| Rotas de documentação do FastAPI (`/docs`, `/docs/oauth2-redirect`, `/redoc`, `/openapi.json`) | **4** |
| **Total de operações HTTP da aplicação** | **207** |

### 2.1 As 6 rotas `/v1` sem autenticação

| Método | Rota | Arquivo:linha | Avaliação |
|---|---|---|---|
| POST | `/v1/auth/login` | `backend/app/api/auth.py:28` | **Correto** — é o login |
| POST | `/v1/auth/primeiro-acesso` | `backend/app/api/auth.py:40` | **Risco** — ver R04 |
| POST | `/v1/auth/logout` | `backend/app/api/auth.py:57` | **Correto** — best-effort |
| GET | `/v1/licenca` | `backend/app/api/licenca.py:27` | **Risco** — ver R05 |
| POST | `/v1/licenca/ativar` | `backend/app/api/licenca.py:32` | **Risco** — ver R05 |
| POST | `/v1/licenca/renovar` | `backend/app/api/licenca.py:44` | **Risco** — ver R05 |

**Contra-evidência (importante):** as rotas públicas **têm guardas de negócio**:

- `/v1/auth/primeiro-acesso` exige que o login exista **e** esteja em
  primeiro acesso, e responde a mesma mensagem para "não existe" e "já tem
  senha" (anti-enumeração) — `backend/app/services/auth_service.py:94-101`.
  Ainda assim, quem souber o login de uma conta em primeiro acesso define a
  senha **sem token e sem convite** — o risco de R04 permanece.
- `/v1/licenca/ativar` **valida a chave/código contra o RedGest**
  (`licensa_service.ativar`) — não é ativação arbitrária.
- `GET /v1/licenca` expõe CNPJ/razão social/estado/contrato, mas a chave é
  mascarada (`licensa_service._mascarar`).
- No **modo leitura**, `POST /v1/auth/primeiro-acesso` **não** está em
  `_CAMINHOS_PERMITIDOS` (`backend/app/main.py:130-141`) → recebe **423**.
  Só `GET/HEAD/OPTIONS` e os caminhos da lista passam
  (`backend/app/main.py:349-355`).

### 2.2 Rotas fora de `/v1`

| Rota | Arquivo:linha | Autenticação | Avaliação |
|---|---|---|---|
| `GET /health` | `backend/app/main.py:405` | **Nenhuma** | **Estático** — não consulta o Neon; devolve `status/version` fixos |
| `GET /docs`, `/redoc`, `/openapi.json`, `/docs/oauth2-redirect` | `backend/app/main.py:261` (`FastAPI(...)` sem `docs_url=None`) | **Nenhuma** | **Risco** — ver R08 |

> `GET /docs` e `/redoc` estão na lista de caminhos permitidos do modo leitura
> (`backend/app/main.py:138-139`).

---

## 3. Bugs corrigidos

### F01 — Agendamento: 401 em **todas** as chamadas de escrita 🔴 alta

**Causa:** o CRUD de Agendamento no cliente (`desktop/printgest/core/api.py`)
não passava o token. `self._post("/v1/agendamento", payload)` chamava
`_headers(None)`, que devolve `{}` — sem `Authorization`. O router do backend
exige `require_nivel(OPERADOR)`.

**Efeito:** *listar* funcionava (passa por `listar_com_filtros`,
`desktop/printgest/core/api.py:216`, que usa `self._token`), mas **criar,
obter, atualizar, concluir e remover** devolviam 401. O módulo de Agendamento
era inutilizável para escrita.

**Correção:** `desktop/printgest/core/api.py:426-441` — as cinco operações
passam `self._token`.

**Teste:** `desktop/tests/test_conexao_servidor.py::test_crud_agendamento_manda_o_bearer`
e `::test_agendamento_precisa_de_token_valido`.

**Verificação de varredura completa:** um scanner percorreu todas as chamadas
`_get/_post/_put/_patch/_delete` do cliente. Restam **6 chamadas cujo token não
vem de `self._token`** — e **todas são públicas por design no backend**:

| Chamada | Linha | Token enviado |
|---|---|---|
| `login` | `api.py:882` | nenhum (é o login) |
| `primeiro_acesso` | `api.py:885` | nenhum (rota pública) |
| `logout` | `api.py:184-197` | **o token capturado** (`alvo`) — envia `Bearer` quando há sessão; sem sessão, é um no-op inofensivo |
| `situacao_licenca` | `api.py:893` | nenhum (rota pública) |
| `ativar_licenca` | `api.py:941` | nenhum (rota pública) |
| `renovar_licenca` | `api.py:949` | nenhum (rota pública) |

Nenhum outro F01 remanescente.

---

### F05 — Estação travava 10 s ao abrir 🟡 média

**Causa:** `_aguardar_daemon_pronto()` (`desktop/printgest/main.py:75`) sondava
`127.0.0.1:8000` **mesmo na estação** — onde o backend está na máquina
servidora. A espera era de 10 s (timeout) só para falhar.

**Correção:** `desktop/printgest/main.py:75-95` — a função retorna imediatamente
quando `modo_estacao()` é verdadeiro.

**Teste:** `desktop/tests/test_conexao_servidor.py::test_aguardar_daemon_pronto_nao_sonda_loopback_na_estacao`
e `::test_aguardar_daemon_pronto_sonda_o_daemon_no_modo_servidor`.

---

### F06 — Logout congelava a janela 🟡 média

**Causa:** `_sair()` (`desktop/printgest/ui/tela_principal.py:2030`) chamava
`self._api.logout()` **na thread da UI**. O `POST /v1/auth/logout` tem timeout
HTTP de 12 s — com o servidor lento ou fora do ar, a janela ficava travada
12 s antes de trocar de tela.

**Correção:** a revogação foi para background (`rodar(...)`), com o **token
capturado** antes de limpar o estado local — um login novo não é revogado por
engano. Novo `Api.revogar_sessao(token)` (`desktop/printgest/core/api.py:184`)
faz o POST sem mexer no estado local; `Api.logout()` (`:199`) continua
best-effort.

**Teste:** `desktop/tests/test_conexao_servidor.py::test_revogar_sessao_usa_o_token_capturado`
e `desktop/tests/test_tela_principal.py::test_sair_nao_bloqueia_a_thread_da_ui`.

---

### R13 — `PRINTGEST_API_PORT` não chegava ao cliente 🟡 média

**Causa:** o desktop sondava a porta **8000 fixa** mesmo com o daemon escutando
em outra porta. O sintoma é "daemon não sobe" com o processo **no ar** — o
guardião achava a porta livre e subia um segundo processo.

**Correção:**
- `desktop/printgest/core/api.py:45` — `porta_api()` lê a variável do ambiente
  **a cada chamada** (o `.env` só é carregado depois do import do módulo).
- `desktop/printgest/core/api.py:63` — `base_url_padrao()` monta a URL com a
  porta resolvida.
- `desktop/printgest/core/api.py:129` — `Api.__init__` aceita `base_url=None` e
  resolve **na hora da criação** (não no import).
- `desktop/printgest/core/daemon.py:33` — `url_saude()` sonda a porta real.

**Teste:** `desktop/tests/test_conexao_servidor.py::test_porta_api_honora_a_variavel_de_ambiente`,
`::test_porta_invalida_cai_no_padrao`, `::test_api_sem_url_resolve_a_porta_na_criacao`,
`::test_daemon_sonda_a_porta_configurada`.

---

### R09 — Instalador: `taskkill` sem conferência + porta ocupada 🔴 alta

> **Corrigido por completo em 2026-12-06** (a versão anterior desta seção
> descrevia uma correção *parcial*).

**Causa:** `EncerrarProcesso` (`installer/PrintGest.iss:116`) capturava o
código de saída do `taskkill` e **nunca o verificava**. Uma falha de permissão
("Access denied") passava despercebida. Além disso, **não havia espera** pela
liberação da porta: o novo `PrintGestAPI.exe` subia com `Address already in
use` e a máquina ficava sem API após a atualização.

**Correção:**
- `EncerrarProcesso` (`:116`) agora é uma **`function` que devolve
  sucesso/falha**: `True` quando o processo foi encerrado (ou não estava em
  execução — código 128), `False` quando o `taskkill` falhou.
- `PortaDoDaemon` (`:146`) lê `PRINTGEST_API_PORT` do `.env` do servidor.
- `PortaEmUso` (`:183`) usa `netstat -ano` para detectar `LISTENING`.
- `AguardarPortaLiberada` (`:233`) espera até 10 s (20 × 500 ms) e **devolve
  `False`** se a porta continuar ocupada.
- `PrepareToInstall` (`:255`) **aborta a instalação** com uma mensagem
  explícita ao usuário quando o encerramento falha ou quando a porta continua
  ocupada — o Inno Setup exibe o texto e não troca os binários.

**Bônus de robustez — ordem de encerramento:** o **desktop é encerrado
primeiro** (`PrintGest.exe`), **depois a API** (`PrintGestAPI.exe`). Enquanto
o desktop estiver vivo, o watchdog interno (`QTimer` de 30 s,
`desktop/printgest/ui/tela_principal.py:1882-1885`) reanimaria o daemon
recém-encerrado e a porta voltaria a ficar ocupada — a espera de 10 s não
bastaria e a atualização abortaria com um falso positivo.

**Detalhe de compilação:** as quebras de linha das mensagens de erro ficaram
numa constante `LinhaDupla` (`:108`) porque o preprocessor do Inno Setup
trata qualquer **linha iniciada por `#`** como uma diretiva — `#13#10` no
início da linha quebrava a compilação.

**Validação:**
- o bloco `[Code]` compila no Inno Setup 6.7.3 (`ISCC`);
- as premissas do `[Code]` foram verificadas **empiricamente** com os comandos
  reais do Windows: `taskkill` devolve **128** para processo inexistente,
  **0** para processo encerrado e **1** para *Access denied* (PID 4); o
  `netstat -ano` lista a porta em `LISTENING` quando há bind, e uma conexão
  `ESTABLISHED` **não** é confundida com porta ocupada;
- `scripts/validar_regra_instalador.ps1` ganhou checks de regressão para
  R09/R02b (verificação estática + **compilação do `[Code]`** quando o ISCC
  está disponível) e roda no CI (job **Build Installers**).

---

### R02b — LEIA-ME do instalador inconsistente com o template 🟡 média

**Causa:** o LEIA-ME gerado por `scripts/empacotar.ps1` anunciava **sempre**
a senha de fábrica `admin123`, mas o template efetivo (`installer/env.instalacao`)
traz `PRINTGEST_ADMIN_INICIAL_PRIMEIRO_ACESSO=true` — o administrador nasce
**sem senha** e define a própria no primeiro acesso
(`backend/app/bootstrap.py:91-103`). O usuário final recebia uma instrução
errada no manual do instalador.

**Correção:** `scripts/empacotar.ps1` passa a **derivar o texto do template
realmente embutido**: o bloco do login do administrador é montado a partir de
`PRINTGEST_ADMIN_INICIAL_PRIMEIRO_ACESSO` lido do `.env` base
(`env.instalacao` → `true`; `env.instalacao.neon` → `false`;
`env.instalacao.example` → `true`).

**Validação:** o texto final foi conferido nos **3 templates** — com `true`
o manual diz que o sistema pede a senha na primeira tela (sem senha de
fábrica); com `false` (ou ausente) diz a senha de fábrica `admin123`.

---

### R06-dev — API exposta na rede em desenvolvimento 🔴 alta

**Causa:** `backend/run_server.py` usava `0.0.0.0` quando a variável
`PRINTGEST_API_HOST` **estava ausente** no `os.environ`. Mas o `.env` **não é
carregado no `os.environ`** em desenvolvimento — então até o dev expunha
login, licença e `/docs` para toda a rede local.

**Correção:** `backend/run_server.py:105` — `resolver_host()` **fail-closed**:
`0.0.0.0` só com `PRINTGEST_API_HOST=0.0.0.0` configurado explicitamente (é
exatamente o que o instalador grava quando a opção "servidor atende estações
na rede" está marcada — `installer/PrintGest.iss:429`). O modo estação nunca
abre para a rede.

**Teste:** `backend/tests/test_run_server_host.py` (4 testes, incluindo uma
regressão que garante que o fallback fail-open sumiu).

---

### BUG-01 — `tenants.primeira_filial()` devolvia `Row`, não `int` 🔴 alta

> Encontrado **pelo próprio job de mypy** do CI, que accuse
> `Row[tuple[int]] | None` onde o tipo declarado era `int | None`.

**Causa:** `db.query(Filial.id).order_by(Filial.id).first()` numa query de
**uma coluna** devolve a `Row` do SQLAlchemy (`(1,)`), não o inteiro `1`.
Confirmado empiricamente:

```
tipo: <class 'sqlalchemy.engine.row.Row'> | repr: (1,)
int(bruto) FALHOU: TypeError: int() argument must be a string, ... not 'Row'
```

**Efeito:** essa `Row` ia parar como `filial_id` em `filial_efetiva()` e
`filial_de_gravacao()` — os dois pontos de gravação/consulta de estoque — e
como lista de ids em `projetos_service.py:154`. No bind do parâmetro, estoura.

**Por que o teste antigo não pegava:** `test_tenants.py` comparava
`filial == db.query(Filial.id).first()` — **Row com Row** (tautologia). Passava
com o bug presente.

**Correção:** `backend/app/services/tenants.py:192` — `.scalar()` com `LIMIT 1`
(o `LIMIT` é obrigatório: `scalar()` sem ele levanta `MultipleResultsFound`
num banco com várias filiais).

**Teste:** `backend/tests/test_tenants.py::test_primeira_filial_em_banco_com_uma_empresa`
(exige `isinstance(filial, int)`) e
`::test_filial_efetiva_e_de_gravacao_devolvem_inteiro_no_legado` (prova que o
valor serve como parâmetro de bind).

**Varredura do mesmo padrão:** existem **3 outras ocorrências** de
`query(Modelo.id) ... .first()` no backend — todas em
`backend/app/services/variacao_service.py:70`, `:103` e `:146`. **Nelas a `Row`
é usada apenas como truthy/non-null para verificar existência**
(`is not None` / `is None`) — o valor nunca é usado como parâmetro, então **não
têm o impacto de bind** do BUG-01. Nenhuma outra ocorrência usa o valor.

**Contra-evidência:** `primeira_filial()` é o fallback **legado**
(single-tenant). Em tenant configurado, `filial_matriz_do_tenant()` /
`filial_de_gravacao()` impedem o fallback global
(`backend/app/services/tenants.py:138-162`). No Neon compartilhado com o CNPJ
do inquilino configurado, o caminho normal **não** passa por
`primeira_filial()`.

---

### BUG-02 — `NameError` no fallback de filial global 🔴 alta

**Causa:** o aviso de "fallback global com N empresas" usava
`global _FALLBACK_AVISADO` sem a variável existir no módulo. Em qualquer banco
com **mais de uma empresa** (exatamente o Neon compartilhado) a leitura
levantava `NameError` e derrubava `tenants.primeira_filial()`.

**Correção:** `backend/app/services/tenants.py:44` — a flag passa a ser
definida no módulo. **12 testes** novos em `backend/tests/test_tenants.py`.

---

## 4. Achados **não** corrigidos (fora do escopo de baixo risco)

### F02 — Limite de estações nunca se aplica 🟡 média

`Api.registrar_estacao()` existe (`desktop/printgest/core/api.py:733`) e o
backend tem o limite implementado (`backend/app/services/estacao_service.py:20`,
`LIMITE_PADRAO = 5`; a 6ª estação em plano de 5 recebe 409 — `registrar()`,
`:51`). Mas **nenhum código do desktop chama `registrar_estacao`**: a varredura
por todo o `desktop/` encontrou só a definição.

**Efeito:** o limite de 5 estações por servidor **nunca é aplicado** — o
controle existe só no backend, e o cliente não registra a estação ao conectar.

**Não corrigido porque:** exige definir o *fingerprint* da estação (o que
identifica a máquina?) e a política de re-registro — decisão de produto.

---

### F04 — `QSettings` tem precedência sobre o `.env` 🟡 média

`desktop/printgest/ui/conexao.py:171-177`: o campo de endereço é preenchido com
`QSettings("PrintGest", "PrintGest ERP")["servidor/endereco"]` e **só** usa
`PRINTGEST_API_URL` do `.env` quando o `QSettings` está vazio.

**Efeito:** se o operador corrigir o `.env` (ex.: o servidor mudou de IP), a
estação **continua usando o endereço antigo** do `QSettings` — sem aviso e sem
forma de o usuário perceber. O `QSettings` só é reescrito quando o usuário
conecta pela tela (`:297`).

**Não corrigido porque:** inverter a precedência muda o comportamento já
instalado nas estações (o endereço escolhido pela tela passaria a ser
ignorado). Precisa de decisão de produto.

---

### R10 — Token de sessão em claro no disco 🟡 média

`desktop/printgest/core/sessao.py:74`: o token é gravado em
`~/.printgest/session.json` **em texto puro**. O hash SHA-256 de 16 caracteres
(`_hash_sessao`, `:59`) é apenas **integridade** — o próprio docstring admite
("não é criptografia"). O arquivo não é cifrado com DPAPI.

**Efeito:** qualquer processo com acesso ao perfil do usuário lê o token e usa
a sessão do usuário. O `boot` gravado (`:71`) limita o uso ao mesmo boot, mas
não protege o arquivo em disco.

**Não corrigido porque:** o repositório já tem o cofre com DPAPI
(`backend/app/core/cofre.py`) — mas mudar o formato do arquivo de sessão
exige migração do que já está instalado.

---

### R11 — Comunicação estação ↔ servidor sem TLS 🟠 alta (produção)

O fluxo empacotado é HTTP puro: o instalador grava o endereço **sem esquema**,
`base_url_padrao()` prefixes `http://` quando não há esquema
(`desktop/printgest/core/api.py:70-75`) e o `uvicorn.run`
(`backend/run_server.py:176`) é chamado **sem `ssl_keyfile`/`ssl_certfile`**.

O token de sessão e todos os dados do ERP (clientes, preços, salários)
trafegam **em claro** pela rede da gráfica.

**Qualificação:** o cliente **aceita** `https://` se o endereço tiver esquema —
a proteção é possível via proxy TLS externo (reverseproxy com certificado
próprio). O que falta é a configuração no fluxo empacotado.

**Não corrigido porque:** exigir HTTPS muda a infraestrutura (certificado
autoassinado, distribuição, pinning no cliente) e é decisão de implantação.

---

### R12 — Sem firewall / sem isolamento de porta na rede 🟠 alta (produção)

**O repositório não cria nem administra nenhuma regra de firewall do Windows**
(varredura por `netsh`/`advfirewall`/`New-NetFirewallRule` → nenhuma
ocorrência em `backend/`, `desktop/`, `installer/`, `scripts/` ou `.github/`).
Existem ocorrências **textuais** em comentários (`installer/env.instalacao:57`
e equivalentes), não em código executável.

Com o daemon em `0.0.0.0:8000`, a **superfície exposta** inclui a API inteira
— o alcance real depende do estado do Firewall do Windows e das regras da rede,
que são externas ao aplicativo.

Combinado com R11 (sem TLS) e com as rotas públicas (R04/R05/R08), qualquer
máquina da rede local que alcance a porta 8000 pode chamar login, primeiro
acesso, ativação de licença e a documentação da API.

---

## 5. Achados que **exigem decisão** do usuário (produção/segurança)

Nenhum item desta seção foi alterado. Todos precisam de uma decisão explícita
antes de qualquer mudança.

> **R02b foi corrigido** (ver seção 3) e saiu desta lista. O **R02** que
> permanece é o `PRINTGEST_ENV=local` no build, não o texto do manual.

| # | Achado | Evidência | Impacto |
|---|---|---|---|
| **R01** | **Credencial do Neon (`neondb_owner`) embutida no pacote do servidor** | `installer/env.instalacao` (gitignored) → copiada para `{app}\PrintGestAPI\.env` pelo `scripts/empacotar.ps1` | A credencial de **owner** do banco compartilhado vai para a máquina do cliente. Deveria ser uma role com menos privilégios (`neondb_authenticator` / `neondb_readwrite`) criada por instalação. |
| **R02** | **`PRINTGEST_ENV=local` neutraliza toda a `validar_producao()`** | `backend/app/core/config.py:159-190` — `if self.env.lower() in {"dev","local","test"}: return`. O build grava `PRINTGEST_ENV=local` (`scripts/empacotar.ps1:158`) | O check de senha de fábrica e de credencial de banco **nunca roda** numa instalação empacotada. **Qualificação:** o `installer/env.instalacao` atual traz `PRINTGEST_ADMIN_INICIAL_PRIMEIRO_ACESSO=true` (`installer/env.instalacao:42`), então o admin nasce **sem senha** e define a própria no primeiro acesso (`backend/app/bootstrap.py:91-103`). O `admin123` só é efetivo se o template tiver `PRIMEIRO_ACESSO=false` — como o fallback `installer/env.instalacao.neon:47`. |
| **R03** | **`PRINTGEST_ENV` default = `dev`** | `backend/app/core/config.py:7` | Instalar **sem** o script de build (ou com um `.env` próprio incompleto) deixa o sistema em `dev` — que também desliga `validar_producao()`. O instalador oficial fuerza `local`, mas o default do código é permissivo. |
| **R04** | **`/v1/auth/primeiro-acesso` é público** | `backend/app/api/auth.py:40` + `backend/app/services/auth_service.py:94-101` | A rota que **define a senha** de um usuário não exige token. Quem souber o login de uma conta em primeiro acesso define a senha. No modo leitura ela é bloqueada (423), mas fora dele fica aberta. Precisa de token de convite / confirmação de posse do login. |
| **R05** | **Rotas de licença públicas** | `backend/app/api/licenca.py:27,32,44` | `GET /v1/licenca` expõe CNPJ, razão social, plano, estado e contrato (a chave é mascarada). `POST /ativar` ativa sem autenticação (mas valida contra o RedGest). `POST /renovar` força revalidação online. Motivação original: a ativação precede o login. |
| **R08** | **`/docs`, `/redoc` e `/openapi.json` públicos** | `backend/app/main.py:261` (`FastAPI(...)` sem `docs_url=None`) | A API inteira fica documentada e legível por qualquer máquina que alcance a porta. |
| **R06-prod** | **Binding `0.0.0.0` sem firewall** | `backend/run_server.py:105` + ausência de regra de firewall | Corrigido o *default*, mas quem liga em rede não tem restrição de origem. |
| **R07** | **Sem rate limit de entrada** | varredura por `rate_limit`/`slowapi`/`limiter` → nenhuma implementação em `backend/app`. As 5 ocorrências de `429` são **tratamento de resposta vinda do RedGest** (`backend/app/services/licensa_service.py:792`, `licensa_contrato_b.py:497`), não limitação de requisições recebidas | O lockout de 5 falhas de login em 30 min existe (`config.py:32-33`), mas **nenhum** limite geral de requisições. `POST /v1/licenca/ativar` pode ser martelado. |
| **R09b** | **Daemon sem serviço do Windows / sem autostart no boot** | `installer/PrintGest.iss` — nenhuma referência a `sc.exe`/`NSSM`/`schtasks`/Task Scheduler | **Correção do enquadramento:** o daemon **não** é um processo filho que morre com o desktop — é iniciado **desanexado** (`subprocess.DETACHED_PROCESS`, `desktop/printgest/core/daemon.py:122`) e **sobrevive** ao fechamento do desktop. O problema real é outro: **não há inicialização automática no boot do Windows** e **não há supervisão por serviço**. Se a máquina do servidor reinicia, o daemon **não volta sozinho** — as estações perdem o servidor até alguém reabrir o desktop no servidor. O watchdog (`desktop/printgest/ui/tela_principal.py:1912-1944`) só existe enquanto o desktop está aberto. |

---

## 6. Débitos de CI corrigidos

| Item | Antes | Depois |
|---|---|---|
| `ruff check .` (backend) | **82 erros** | 0 |
| `ruff format --check .` (backend) | 1 arquivo fora do padrão | 0 |
| `mypy app --ignore-missing-imports` | **6 erros** (dívida pré-existente) | 0 |
| `Backend Tests` (job do CI) | **vermelho** | verde |
| `test_cofre_unitario.py::test_proteger_texto_simples` | **falhava no Linux** (assumia DPAPI sem o guard do teste irmão) | Windows-only, como o irmão |

O `mypy` acusou o bug da `Row` (BUG-01) — a dívida de tipagem pagou por ela.

---

## 7. Lacunas de teste

| Lacuna | Onde | Observação |
|---|---|---|
| Teste **integrado** estação ↔ servidor | — | Todos os testes usam `httpx.MockTransport`. Não há teste que suba o backend de verdade e conecte um `Api` real pela rede. |
| `Address already in use` na atualização | — | **Fechado (R09):** `AguardarPortaLiberada` devolve sucesso/falha e `PrepareToInstall` **aborta** a instalação. As premissas (`netstat -ano` + `LISTENING`) foram verificadas empiricamente; a regressão está coberta por `scripts/validar_regra_instalador.ps1` (estático + compilação do `[Code]`). Falta o teste **end-to-end** do instalador real. |
| `taskkill` com falha de permissão | — | **Fechado (R09):** os códigos do `taskkill` (128 = inexistente, 0 = encerrado, 1 = *Access denied*) foram medidos com o comando real, e o caminho de falha agora **aborta** a instalação. Falta o teste **end-to-end** do instalador real. |
| Concorrência de 2 desktops na mesma estação | — | Não coberto (o `QSettings` sharing + 2 processos). |
| Re-registro de estação | — | Coberto **no backend** (`test_escopo_tenant.py`), mas **não** no desktop — porque o cliente nunca chama (F02). |
| TLS / HTTPS | — | Não coberto — não existe no fluxo empacotado (R11). |
| Rate limit | — | Não coberto — não existe (R07). |
| Firewall | — | Não coberto — não existe (R12). |
| Contagem de rotas × autenticação | — | Existe, mas o relatório foi o primeiro a medir: a contagem por regex errava (133 × 182 × 202). Vale um teste que importe o app e conte. |

---

## 8. Resumo

| Severidade | Corrigidos | Não corrigidos / decisão |
|---|---|---|
| 🔴 alta | **5** (F01, R09, R06-dev, BUG-01, BUG-02) | **4** (R11, R12, R01, R02) |
| 🟡 média | **4** (F05, F06, R13, R02b) | **4** (F02, F04, R10, R04/R05/R08) |
| 🟠 produção | — | **4** (R06-prod, R07, R09b, R03) |
| 🟢 dívida | **3** (ruff, mypy, cofre) | — |

**Total de testes novos:** 15 (conexão) + 12 (tenants) + 32 (versionamento) +
17 (tour) + 2 (validador) + 1 (cofre) = **79**, mais **10 checks de mutação**
do validador do instalador (R09/R02b) — todos verificados como *fail* quando
o bug é reintroduzido.

**Validação final:** backend **772 passed, 5 skipped** (CI, Linux) ·
**775 passed, 2 skipped** (Windows) · desktop **661 passed, 4 xfailed** ·
`ruff check` / `ruff format --check` / `mypy app` limpos ·
`scripts/validar_versao.py` ok · `ISCC` compila o `[Code]` do instalador ·
`scripts/validar_regra_instalador.ps1` verde (inclui a compilação do
`[Code]`) · **CI com 3/3 jobs verdes** na `main`.
