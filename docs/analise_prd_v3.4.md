# Análise do PRD v3.4 — PrintGest ERP (consolidado)

**Data:** 07/12/2026 · **Base:** PRD v3.4.0 (`C:\Users\renan\Downloads\PRD_v3.4_PrintGest_ERP_Consolidado.md`, seções normativas 0–16) × código em `main` (`baaaa5f`) × `docs/varredura-conexao-servidor-estacao.md` (06/12/2026).

**Veredito:** o PRD v3.4 é um documento maduro e internamente coerente, e **o código atual não está pronto para disponibilizar estações em produção**. As fases P4.1 e P4.2 (pré-requisitos de LAN) e P5 (sincronização/DLQ) estão, na prática, **não implementadas**. Existe uma **divergência estrutural** anterior a qualquer requisito: o produto usa **Neon como banco operacional compartilhado**, enquanto o PRD define **PostgreSQL local como única fonte operacional** (RF-DB-01/02, §3.1). Além disso, há **11 decisões marcadas como "Pendente de validação"** que, pela própria regra §0.4, não são contrato implementável.

**Nenhuma linha de código foi alterada nesta análise.** Nenhum SQL foi executado no Neon. Nenhuma credencial foi lida, copiada ou registrada.

Legenda: ✅ conforme · ⚠️ parcial · ❌ ausente/divergente · ⛔ depende de decisão pendente.

---

## Decisões do usuário (07/12/2026)

| # | Tema | Decisão registrada | Consequência para o plano |
| --- | --- | --- | --- |
| 1 | D-ESTRUTURAL | **Manter o Neon como banco operacional** | RF-DB-01/02, §1.1 ("PostgreSQL local é a única fonte operacional") e §10.1.2 ("desligar internet não interrompe operação") permanecem **formalmente divergentes**. Registrar como **exceção aprovada (waiver)** com aprovador = usuário, data 07/12/2026; não reabrir a discussão em cada RF. Efeito colateral a acompanhar: toda gravação depende do Neon, então as fases P4.1/P4.2 devem tratar indisponibilidade de internet como risco operacional (já mitigado pelo keep-alive e pelo outbox, mas sem promessa de operação offline). |
| 2 | D-LAN-01 | **Porta TCP 8765 — aplicada em 08/12** | Aplicada em backend (`.env.example`, `config.py`), cliente (`api.py`, `daemon.py` — inclusive a sonda HTTPS), instalador (`PortaPadraoDaemon` e textos do wizard), scripts de teste/fumaça e documentos operacionais. **Documentos históricos** (`CHANGELOG.md`, `mockups/`, PRDs antigos, varredura de 06/12) permanecem como registro — não alterar. |
| 3 | D-LAN-02 | **Opção A aprovada (certificado local + pin)** | Proposta em `docs/decisao-D-LAN-02.md`. Transporte, validação/pinning e distribuição pelo instalador implementados em 08/12 (§10). |
| 4 | D-P4 + D-FISC-01 | **Adiar para atualizações futuras** | Nenhuma alteração agora: modo leitura continua bloqueando escrita (inclusive fechamento de caixa), e rotas de consulta/download de XML/DANFE permanecem ausentes. RF-ML-06..10 ficam como ❌ com "adiado por decisão", não mais como ⛔ ativo. |
| 5 | D-P7 | **Matriz candidata completa do §7.2 aprovada** | IDs canônicos (`CADASTROS`, `RBAC`, `OS_ORCAMENTO`, `VENDA_BALCAO`, `COMPRAS_ESTOQUE`, `AGENDAMENTO`, `FINANCEIRO`, `FISCAL_NFE`, `RELATORIOS`, `MULTIFILIAL`), dependências propostas, distribuição por plano, entitlements `backup_nuvem` e limites de referência (`max_estacoes` 5/10, `max_filiais` 1/contrato) — todos aprovados em 07/12. O gating legado (`gating.py:35-55`, prefixos de rota v3.0) deve ser migrado para os IDs canônicos antes de ser ligado em produção (`config.py:75`). |
| 6 | D-F1 | **Manter direct-to-Neon com RLS** | Preserva a arquitetura atual do Sync Agent (`sync_service.py`, `cofre_sync`, `consolidado.evento_sync` com RLS). A DLQ local e o replay continuam no servidor da unidade; não há relay. |
| 6 | D-F2 | **CNPJs distintos da mesma raiz** | Cada filial com CNPJ próprio sob a mesma raiz, sujeito ao contrato RedGest (D-07). Afeta identidade de tenant e o cadastro de filiais — verificar antes de P5. |
| 7 | Ordem das correções dos achados R | **Seguir a ordem de `docs/varredura-conexao-servidor-estacao.md`** | Sequência literal do arquivo (§4 depois §5): **F02 → F04 → R10 → R11 → R12 → R01 → R02 → R03 → R04 → R05 → R08 → R06-prod → R07 → R09b**. Aplicar a esta fila, não à ordem de severidade. |
| 8 | Início da implementação | **Começar pela fila R, na ordem dada** | F02, F04 e R10 executados em 07/12 (§9); a fila **para em R11** até a aprovação da opção da D-LAN-02. |

> A mudança de porta (item 2) e a proposta TLS (item 3) **não foram implementadas**: item 2 está aprovado, mas o rollout entra na fase P4.1 com o firewall e o cliente coordenados; item 3 é uma proposta aguardando aprovação da opção A/B/exceção D.

---

## 1. Regras de precedência aplicadas

- Seção normativa v3.4 > Anexo Histórico A (v3.3) nos pontos em que há substituição explícita (§0, item 1).
- PRD RedGest v4.5.1 continua sendo a fonte normativa do licenciamento (§0, item 2).
- PRD v3.0 continua sendo a fonte do escopo funcional de negócio não reproduzido na v3.3 (§0, item 3).
- Decisão marcada como **Pendente de validação** não é contrato implementável até aprovação do responsável indicado (§0, item 4) — por isso os itens D-P4, D-P7, D-F1, D-F2, D-LAN-01, D-LAN-02, D-FISC-01, D-M1, D-INST-01, D-P3 e D-P5 aparecem como ⛔, não como ❌.

---

## 2. Divergência estrutural: Neon operacional × PostgreSQL local

| PRD v3.4 | Código atual |
| --- | --- |
| §1.1: "O PostgreSQL local é a única fonte operacional da unidade." | O daemon opera contra `PRINTGEST_DATABASE_URL` apontando para Neon; o `scripts/empacotar.ps1:157-158` grava `PRINTGEST_API_HOST=127.0.0.1`, `PRINTGEST_ENV=local` e a URL do Neon no `.env` do servidor. |
| §0.3: "Neon: infraestrutura externa usada para **espelho de backup e consolidação**; **não é banco operacional** da unidade." | `docs/varredura-conexao-servidor-estacao.md:50`: "Neon Postgres (projeto compartilhado, multi-tenant por CNPJ)". |
| §3.1: "Decisão: o PostgreSQL local é a única fonte operacional. O custo de instalador maior é aceito." | `installer/PrintGest.iss:78`: "PostgreSQL removido (usa Neon)"; `backend/app/core/postgres_embarcado.py` existe, mas **não participa do fluxo empacotado**. |
| RF-DB-01: instalador instala/registra PostgreSQL como serviço Windows. | Nenhum serviço Windows é criado (`installer/PrintGest.iss` não referencia `sc.exe`/NSSM/schtasks); o daemon é iniciado desanexado pelo desktop (R09b). |
| RF-DB-02: PostgreSQL escuta apenas em `127.0.0.1`. | O módulo embarcado **respeita** loopback (`postgres_embarcado.py:38-56` rejeita host ≠ 127.0.0.1/localhost/::1) — mas o banco efetivo está na internet, com `sslmode=require`. |

**Consequência prática:** não é possível "corrigir" essa divergência com uma mudança de baixo risco. Migrar a fonte operacional para PostgreSQL local altera topologia, instalador, cofre de segredos, licenciamento por instalação, backup e sync — é uma decisão de arquitetura/produto que **precisa ser tomada antes de P4.1**, porque P4.1 pressupõe "servidor da unidade + PostgreSQL local" (§2.1). Registro como **D-ESTRUTURAL** na §7.

**Isolamento multi-tenant hoje:** feito por filtro de aplicação (`backend/app/services/tenants.py:223,250`, `criterio_filial`/`filial_de_gravacao`), não por RLS. RLS existe **somente no banco consolidado** (`backend/sql/consolidacao_neon.sql:19-26`, `consolidado.evento_sync`), que é um projeto/branch separado. Mantido intacto; nenhuma alteração de tenant foi feita.

---

## 3. Conformidade por família de requisitos

### 3.1 Rede local, estações e API (RF-LAN / RF-API)

| RF | Status | Evidência no código |
| --- | --- | --- |
| RF-LAN-01 API HTTP(S) REST/JSON | ⚠️ | HTTP/JSON versionado existe, mas sem TLS (ver RF-LAN-02). |
| RF-LAN-02 HTTPS/TLS na LAN + certificado local | ❌ | `backend/run_server.py:176-182`: `uvicorn.run(...)` sem `ssl_keyfile`/`ssl_certfile`; `desktop/printgest/core/api.py:63-75` prefixa `http://`. É o achado R11. |
| RF-LAN-03 Cliente valida certificado | ❌ | Não há `verify`/`certificado`/pinning em `desktop/printgest/ui/conexao.py` nem no cliente HTTP; `_novo_cliente` usa `trust_env=False` (`api.py:28-42`), mas isso **não** é validação de certificado. |
| RF-LAN-04 PostgreSQL em loopback | ⚠️ | Válido para o módulo embarcado; o banco operacional real é Neon (ver §2). |
| RF-LAN-05 Bind em interfaces autorizadas | ⚠️ | `resolver_host` é fail-closed (`run_server.py:105-119`), mas o instalador grava `PRINTGEST_API_HOST=0.0.0.0` quando o operador marca rede (`PrintGest.iss:429`, `config.py:12`), sem escopo de sub-rede. |
| RF-LAN-06 JSON UTF-8 / ISO 8601 / UTC | ⚠️ | FastAPI serializa JSON; modelos usam `DateTime(timezone=True)`; não há contrato explícito de normalização UTC documentado/testado. |
| RF-LAN-07 Idempotência em escrita | ❌ | Nenhum header `Idempotency-Key` é aceito nas rotas; o único uso é o **cliente** do RedGest (`licensa_service.py:163-173`). |
| RF-LAN-08 `X-Correlation-ID` + versão do cliente | ⚠️ | Existe correlação por **`X-Request-ID`** (`main.py:374-399`, `deps.py` contextvar), mas não `X-Correlation-ID`; não há versão de cliente em header. |
| RF-LAN-09 Exibir endereço/hostname/porta na instalação | ❌ | O wizard pede o endereço apenas no modo estação; não exibe endereço LAN do servidor. |
| RF-LAN-10 Reserva DHCP / não alterar roteador | ✅ | O instalador não toca no roteador (ausência confirmada). |
| RF-LAN-11 Cadastro manual de IP/hostname/porta | ✅ | `desktop/printgest/ui/conexao.py:45,161-177,297` e página de modo do instalador (`PrintGest.iss:380-387`). |
| RF-LAN-12 Descoberta mDNS auxiliar | ❌ | Inexistente; conexão sempre manual. |
| RF-LAN-13 Mudança de IP / redescoberta | ⚠️ | Há tela de conexão editável, mas sem redescoberta nem "última conexão" exibida. |
| RF-LAN-14 Não trocar de servidor/filial silenciosamente | ⚠️ | Não há troca automática, mas `QSettings` tem precedência sobre o `.env` (F04), o que pode trocar o endereço efetivo sem aviso. |
| RF-LAN-15 Autenticação do usuário final | ✅ | `POST /v1/auth/login` exige login/senha; identidade do dispositivo não substitui sessão. |
| RF-LAN-16 Registro de estação com tipo (desktop/tablet) e datas | ⚠️ | `Estacao` tem `id`, `nome`, `fingerprint`, `ultimo_acesso`, `criado_em` (`models/plataforma.py:59-79`), mas **não tem `tipo`** nem `id_evento`; `registrar_estacao` (`api.py:733`) **não tem chamador** no desktop (F02). |
| RF-LAN-17 Identificador técnico ≠ fingerprint de licença | ✅ | `Estacao.fingerprint` é independente do fingerprint de hardware da licença (`config.py:68`). |
| RF-LAN-18 Expiração por inatividade + revogação | ✅ | `UsuarioSessao` com `token_hash`, `expira_em`, `encerrada` (`models/core.py:143-155`); renovação deslizante (`deps.py:74-76`); `revogar_sessoes` chamado em alteração de senha (`usuarios.py:178`, `cadastros.py:186`). |
| RF-LAN-19 Credenciais não em texto puro | ❌ | Senhas haveadas com PBKDF2 (`core/security.py:11-15`) e token **no servidor** é `token_hash` ✅; mas o **desktop grava token de sessão em claro no disco** (R10) e o pacote do servidor embute credencial de owner do Neon (R01). |
| RF-LAN-20 RBAC no servidor | ✅ | Dependencies de nível (`admin`, `gerente`, `operador`, `caixa`) aplicadas nas rotas. |
| RF-LAN-21 Rate limit + auditoria de força bruta | ⚠️ | Lockout de 5 falhas/30 min (`config.py:32-33`, `auth_service.py:60-62`) e log de auditoria existem; **nenhum rate limiter geral** (R07). |
| RF-LAN-22 Timeout 3 s conexão / 10 s resposta | ⚠️ | Cliente usa `TIMEOUT = 12.0` (`api.py:23`) e um timeout separado de 95 s para ativação; não há 3 s de conexão distinto. |
| RF-LAN-23 3 tentativas, backoff 1/2/4 s + jitter | ❌ | `_enviar` faz **1** retry, sem backoff/jitter (`api.py:1051-1067`). |
| RF-LAN-24 Não repetir escrita sem idempotência | ✅ | `_enviar` só repete GET/PUT/PATCH/DELETE; POST falha direto (`api.py:1051-1058`). |
| RF-LAN-25 Não repetir 4xx de auth/validação/conflito | ✅ | Retry limitado a falha de transporte. |
| RF-LAN-26 Ao reconectar, consultar estado atual | ⚠️ | Há restauração de sessão e checagem `/me` (`desktop/printgest/main.py:165-177`), mas sem reconsulta sistemática do registro em edição. |
| RF-LAN-27 Diferenciar 6 causas de falha na UI | ⚠️ | `_detalhe`/`ultimo_status` (`api.py:98-125,1127-1144`) cobrem parte; não há "certificado inválido" nem "versão incompatível". |
| RF-LAN-28/29 Heartbeat 30 s / 90 s | ❌ | Nenhum heartbeat em `backend/` ou `desktop/`. |
| RF-LAN-30 Heartbeat ≠ regra de 7 dias | ⚠️ | A regra de 7 dias existe (`estacao_service.py:19`, `DIAS_ATIVA=7`), mas não há heartbeat para distinguir. |
| RF-LAN-31 Painel com tipo, online/offline, usuário | ❌ | Painel de estações mostra apenas nome/fingerprint/último acesso/dias inativa/situação (`desktop/.../ui/modulos/plataforma.py:150-151`). |
| RF-LAN-32 Falha de heartbeat não apaga sessão/dados | ⚠️ | Sem heartbeat, comportamento é o do retry transporte; não há política explícita. |
| RF-LAN-33 Servidor indisponível → estado claro | ⚠️ | Indicadores "online/offline" existem (`tela_principal.py:1903-1904`); falta a mensagem acionável completa. |
| RF-LAN-34 Sem escrita local para sync automático | ✅ | Cliente nunca grava operação local para sincronizar depois. |
| RF-LAN-35 Não simular sucesso sem confirmação | ✅ | Cliente trata exceção/erro HTTP; não exibe sucesso em timeout. |
| RF-LAN-36 Preservar rascunho em memória/local | ⚠️ | Parcial em alguns formulários; não há política geral. |
| RF-LAN-37 Retorno do servidor: conferir antes de repetir | ❌ | Sem chave de idempotência, orientação depende do usuário. |
| RF-LAN-38 Servidor local ≠ falta de internet | ⚠️ | A UI distingue indicadores, mas o daemon depende do Neon para gravar (§2). |
| RF-LAN-39 Painel de saúde completo | ❌ | `GET /health` devolve só `{status, service, version}` (`main.py:405-407`); `diagnostico_service.py` cobre licença, não disco/certificado/heartbeat. |
| RF-LAN-40 Procedimento de recuperação documentado | ❌ | `docs/topologia_homologacao.md` cobre homologação, não o procedimento formal da v3.4. |
| RF-LAN-41 Rotas versionadas `/api/v1/...` | ❌ | Prefixo real é **`/v1`** (`backend/app/api/__init__.py:27`); `/api/v1` aparece apenas em docstrings de integração com o RedGest. |
| RF-LAN-42 `api_version`, `server_version`, min/max cliente no health | ❌ | `main.py:405-407`. |
| RF-LAN-43 `CLIENT_VERSION_UNSUPPORTED` | ❌ | Nenhuma ocorrência no repo. |
| RF-LAN-44 Mudanças aditivas / janela de compatibilidade | ⚠️ | Prática informal; sem contrato documentado. |
| RF-LAN-45 Impedir downgrade automático do banco | ✅ | Startup roda `alembic upgrade head` (`core/migrations.py:76`); não há caminho de downgrade automático. |
| RF-API-01..05 Envelope de erro uniforme | ❌ | Handlers devolvem `{"detail": ...}` (`main.py:282-338`); apenas o gating adiciona `codigo` (`gating.py:110-115`). Sem `mensagem`, `detalhes`, `correlation_id`, `timestamp` no corpo. |
| RF-API-06 Semântica 423/403/409/503 | ✅ | Preservada no licenciamento/gating/modo leitura. |
| RF-API-07 Stack trace protegido no cliente | ✅ | Handlers registram no servidor e devolvem mensagem sanitizada. |

### 3.2 Firewall (RF-FW)

**Estado em 08/12:** R12 parcialmente corrigido no instalador. RF-FW-01/02/03/04/06/07/08/12/13/14/15 ⚠️; RF-FW-05/09/10/11 ❌.

- **Implementado:** `netsh advfirewall firewall add/delete rule` no modo servidor (`PrintGest.iss`, funcao `GarantirRegraFirewall`), nome estavel `PrintGest Local API`, `protocol=TCP localport=8765`, `profile=Private`, `remoteip=LocalSubnet`, idempotente (apaga e recria), removido na desinstalacao (`[UninstallRun]`). Falha gera MsgBox com o comando assistido (RF-FW-08/15). Estacao nao abre porta (RF-FW-13) e nao ha regra para PostgreSQL (RF-FW-14).
- **Limitacao:** `PrivilegesRequired=lowest` (`PrintGest.iss:30`) significa que `netsh` normalmente falha sem elevacao — o operador precisa executar o comando assistido como Administrador. Reavaliar antes do piloto (RF-FW-08).
- **Pendente:** RF-FW-05 (exibir nome/protocolo/porta/perfil/escopo na UI — hoje so log), RF-FW-09 (painel de saude checar escuta e regra), RF-FW-10 (teste de conexao com endereco/porta/TLS/resultado — parcial), RF-FW-11 (trocar porta coordena cliente, certificado e regra).

### 3.3 Empacotamento, instalação, atualização (RF-INST)

| RF | Status | Evidência |
| --- | --- | --- |
| RF-INST-01 Instaladores separados | ❌ | **Um** instalador (`installer/PrintGest.iss:40`, `PrintGest-Setup-{#VersaoApp}`) com página "Tipo de instalação" (`modo.txt`, `RbServidor`/`RbEstacao`, `:310-497`). É ⛔ D-INST-01? Não: D-INST-01 é sobre Linux; a separação é decisão de engenharia — ver §7. |
| RF-INST-02 Servidor inclui PostgreSQL, agendador, daemon de saúde | ❌ | PostgreSQL removido (`:78`); daemon não é serviço (R09b); não há agendador de backup. |
| RF-INST-03 Estação só cliente | ⚠️ | O modo estação instala os mesmos binários, sem daemon ativo. |
| RF-INST-04 Cliente tablet sem banco | ⚠️ | Cliente tablet não existe (fora de escopo até aprovação de tecnologia, §4.1). |
| RF-INST-05 Detecção prévia de instalação/arquitetura/serviços | ⚠️ | Detecta instalação anterior e versão para atualização; não detecta arquitetura/serviços. |
| RF-INST-06/07/08 Program Files + ProgramData | ❌ | `DefaultDirName={localappdata}\Programs\PrintGest` (`PrintGest.iss:25`) —AppData, não Program Files; não há separação de dados mutáveis. |
| RF-INST-09 Conta de serviço de menor privilégio | ❌ | Não há serviço. |
| RF-INST-10/11 Segredos no cofre, não em `.env` | ❌ | `scripts/empacotar.ps1:157-162` grava segredos no `.env`; `installer/env.instalacao` (gitignored) contém credencial de owner do Neon → **R01**. |
| RF-INST-12 Instalação transacional com diagnóstico | ⚠️ | Atualização trata encerramento de processos e porta ocupada (R09 corrigido); instalação limpa não é transacional. |
| RF-INST-13 Falha parcial não expõe PostgreSQL | ⚠️ | PostgreSQL não é instalado; mas a falha pode deixar `0.0.0.0:8000` sem regra de firewall. |
| RF-INST-14 Servidor pronto só após banco/migrations/API/saúde | ⚠️ | `validar_producao()` + migrations + bootstrap + probe `/health` existem; `PRINTGEST_ENV=local` desliga o validador (R02). |
| RF-INST-15 Estação sem internet | ✅ | Cliente fala apenas com o servidor local. |
| RF-INST-16 Configurar IP/hostname/porta | ✅ | Tela de conexão e wizard. |
| RF-INST-17 Estação não abre porta nem instala banco | ✅ | Confirmado. |
| RF-INST-18 Atualizações assinadas | ❌ | `atualizacao.py:78-93` valida **sha256** do manifesto e host GitHub; **sem assinatura**. |
| RF-INST-19 Backup antes de migration | ❌ | Nenhum backup automático no update. |
| RF-INST-20 Coordenação parada/backup/migration/binários/reinício | ⚠️ | Coordena parada de processos e substituição de binários; sem backup/migration. |
| RF-INST-21 Cliente não aplica migration | ✅ | Cliente não acessa banco. |
| RF-INST-22 Aviso de versão mínima exigida | ❌ | Sem `CLIENT_VERSION_UNSUPPORTED`. |
| RF-INST-23 Recuperação de falha preserva dados | ⚠️ | Dados preservados; sem instrução formal de recuperação. |
| RF-INST-24 Sem downgrade automático de schema | ✅ | `alembic upgrade head` apenas. |
| RF-INST-25 Desinstalar cliente remove só binários/atalhos | ⚠️ | `[UninstallDelete]` remove `modo.txt` e `.env` do cliente — config, não dado. |
| RF-INST-26 Desinstalar servidor não apaga dados | ✅ | Comentário explícito em `PrintGest.iss:88-91`: `.env`, cofres, dumps e backups não são apagados. |
| RF-INST-27 Remoção de dados exige confirmação reforçada | ❌ | Não há fluxo de remoção de dados. |
| RF-INST-28 Remove serviços/regras do produto | ❌ | Não há serviço nem regra para remover. |
| RF-INST-29 Modo Reparar | ❌ | Inexistente. |
| RF-INST-30 Não desativar licença na desinstalação | ✅ | Nenhuma chamada ao RedGest no uninstall. |
| RF-INST-31/32 Verificação de espaço livre | ❌ | Nenhum `disk_usage` em `backend/`, `scripts/` ou `installer/`. |
| RF-INST-33 Local de dados local, não compartilhamento de rede | ⚠️ | Destino de backup aceita qualquer diretório existente (`backup_service.py:82`) — inclusive share de rede (ver RF-BK-06). |

### 3.4 Banco, backup e disco (RF-DB / RF-BK / RF-NF)

| RF | Status | Evidência |
| --- | --- | --- |
| RF-DB-01 PostgreSQL local como serviço | ❌ | Ver §2 (divergência estrutural). módulo `postgres_embarcado.py` existe, mas não é usado no pacote. |
| RF-DB-02 PostgreSQL em loopback | ⚠️ | Módulo embarcado força loopback; banco operacional é Neon. |
| RF-DB-03 Usuário de aplicação com privilégio mínimo no cofre | ❌ | Credencial de **owner** embutida no pacote (R01). |
| RF-DB-04 Migrations Alembic idempotentes | ✅ | `core/migrations.py:76`, `main.py:240`. |
| RF-DB-05 Verificação de integridade no startup | ⚠️ | Conexão/migrations/bootstrap existem; **sem verificação de espaço em disco**. |
| RF-DB-06..10 Limiares de disco (20%/10 GB, 10%/5 GB, 2 GB) | ❌ | Nenhuma checagem de espaço livre no código. |
| RF-DB-11 Logs rotacionados | ✅ | `main.py:77` `backupCount` com rotação; `log_seguranca.py` mascara segredos. |
| RF-BK-01 `pg_dump -Fc` diário agendado | ❌ | `backup_service.py:163-207` gera `-Fc`, mas **só por rota manual**; `horario` é configurado mas nunca agendado (`main.py` só agenda sync, fechamento de caixa e renovação). |
| RF-BK-02 Retenção 14 dias + rotação | ⚠️ | `rotacionar()` existe (`backup_service.py:218-233`), mas é manual. |
| RF-BK-03 Backup manual restrito a Admin | ✅ | `POST /v1/plataforma/backup/executar` com `_=admin` (`api/plataforma.py:279-281`). |
| RF-BK-04 Resultado registrado e visível | ✅ | `ultimo_backup_em/ok/tamanho` em `BackupConfig`. |
| RF-BK-05 Backup disponível em **qualquer** estado de licença | ❌ | **Divergência código × docstring:** `backup_service.py:7` afirma isso, mas o middleware de modo leitura (`main.py:349-371`) bloqueia **todo POST** fora da lista `_CAMINHOS_PERMITIDOS` (`:130-141`) — `POST .../backup/executar` recebe 423. |
| RF-BK-06 Validação de destino de rede | ❌ | `backup_service.py:82` apenas `Path(destino).is_dir()`; sem teste de escrita/espaço. |
| RF-BK-07 Backup local de contingência | ❌ | Inexistente. |
| RF-BK-08 Validar código de saída, tamanho e integridade | ⚠️ | Valida `returncode`, `arquivo.exists()` e `st_size` (`:187-188`); **sem teste de integridade** (`pg_restore --list`). |
| RF-BK-09 Painel com último válido/destino/duração/idade | ⚠️ | `obter()` devolve parte dos campos; sem duração/idade/validação. |
| RF-BK-10 Restore com validação e auditoria | ❌ | `script_restauracao()` expõe comando seguro (`:210-215`), mas sem validação, confirmação reforçada ou log de auditoria. |
| RF-BK-11 Sem segredos no backup | ✅/⚠️ | `client_secret` fica no cofre DPAPI (`models/licenca.py:73-77`); senhas são hashes; mas o dump contém dados pessoais e hashes — exige destino protegido. |
| RF-BK-12 Teste de restore a cada release | ❌ | Nenhum teste automatizado de restore real; `tests/test_plataforma.py` mocka `pg_dump`. |
| RF-BK-13 Backup restaurável após teste de leitura | ❌ | Inexistente. |
| RF-BK-14 Alerta de 24 h/72 h | ❌ | Inexistente. |
| RF-NF-01 p95 < 300 ms com 5 estações | ❌ | Sem medição/critério de performance automatizado. |
| RF-NF-02 Falha de internet não impede LAN | ⚠️ | Comunicação interna é LAN, mas gravação passa pelo Neon (§2). |
| RF-NF-03 Servidor fora → interface explica e preserva rascunho | ⚠️ | Parcial (ver RF-LAN-33/36). |
| RF-NF-04 Logs rotacionados e sem segredos | ✅ | Ver RF-DB-11. |
| RF-NF-05 Relógios injetáveis | ✅ | `licensa_service._agora()` centraliza o relógio. |
| RF-NF-06 Serviços Windows com inicialização automática | ❌ | Daemon desanexado, sem serviço/autostart (R09b). |
| RF-NF-07 Limite de estações por plano | ⚠️ | Backend aplica (`estacao_service.py:20,51,71`), mas cliente nunca registra estação (F02) → limite nunca é efetivo. |
| RF-NF-08 Windows 10/11 64 bits | ✅ | Alvo do PyInstaller/Inno Setup. |
| RF-NF-09 Touch/resolução/navegadores do tablet | ⛔ | Depende de aprovação de tecnologia (§4.1) e de D-M1. |
| RF-NF-10 Auditoria correlacionável cliente/API/Sync | ❌ | Correlação por `X-Request-ID` existe, mas não é propagada ao cliente nem ao Sync Agent. |

### 3.5 Filiais e sincronização (RF-SY)

**Contexto:** o que existe hoje é o desenho v3.3 — outbox `evento_sync`, `uuid` como chave de idempotência, envio em lotes ao `consolidado.evento_sync` no Neon com RLS por `app.filial_id`, `ON CONFLICT DO NOTHING`, descida de mestres por versão/cursor. Funciona como consolidação básica; **não** atende ao contrato v3.4.

| RF | Status | Evidência |
| --- | --- | --- |
| RF-SY-01 Evento na mesma transação | ✅ | `criar()` faz `flush()` → `ao_salvar()` → `commit()` (`crud.py:127-144`); `venda_service.py:590-606`. |
| RF-SY-02 Entrega pelo menos uma vez / reenvio com mesmo uuid | ✅ | `registrar_evento` é idempotente por `uuid` (`filial_service.py:174-180`); `sync_service.py:7-8`. |
| RF-SY-08 Campos completos do evento | ❌ | Faltam `schema_version`, `tentativas`, `status`, `ultimo_erro`, `proxima_tentativa_em`, `correlation_id` (`models/plataforma.py:32-56`). |
| RF-SY-09 Chave `(filial_id, seq)` monotônica | ⚠️ | `seq` é por filial, mas atribuído por `max(seq)+1` (`filial_service.py:153-159`) — sujeito a corrida sob concorrência. |
| RF-SY-10 Unicidade de `(filial_id, seq)` e `event_id` | ❌ | Só `uq_evento_sync_uuid` e índice **não único** `idx_evento_sync_fila` (`:36-39`). |
| RF-SY-11 Sequência na mesma transação | ⚠️ | Evento e alteração são transacionais, mas `seq` é calculado fora de um constraint atômico. |
| RF-SY-12 Ordem crescente por filial | ✅ | `eventos()` ordena por `seq`. |
| RF-SY-13 Cursor por filial + bloqueio de lacunas | ❌ | Não há cursor de eventos por filial nem detecção de lacuna. |
| RF-SY-14 Outbox transacional | ✅ | Ver RF-SY-01. |
| RF-SY-15/16 Consumidor único/idempotente | ✅ | `uuid` é PRIMARY KEY no consolidado; `ON CONFLICT DO NOTHING` (`sync_service.py:30-102`). |
| RF-SY-17 Confirmação só após durabilidade | ✅ | `marcar_enviados` após `conn.commit()` (`sync_service.py:102-113`). |
| RF-SY-18 Timeout = resultado desconhecido | ⚠️ | Reenvia o mesmo `uuid`, mas sem consulta explícita do resultado anterior. |
| RF-SY-19 Payload imutável + compensação | ❌ | Não há evento compensatório. |
| RF-SY-20..30 DLQ (tabela, campos, retry, classificação, painel, replay de ação, auditoria, export) | ❌ | **Nenhuma tabela `sync_dead_letter`**, nenhuma rota de reprocessamento/exportação, nenhum painel de DLQ. Retry é **global por falha do agente** (`main.py:231-233`) com backoff `60,300,900,3600` (`config.py:140`), não 1/2/5/15/30/60 min por evento (RF-SY-24). |
| RF-SY-31..36 Replay, lacunas, reconciliação p/ restore | ❌ | Inexistente. |
| RF-SY-37..41 Mestres versionados/conflitos | ⚠️ | `consolidacao_service.py:50-81,106-171` tem cursor por filial+entidade, `versao` e fila de conflitos; sem "data de vigência" explícita nem bloqueio de cursor por dependência (RF-SY-39). |
| RF-SY-42 Identificador global/transferência | ⚠️ | `TransferenciaEstoque` tem `numero` (por filial, não global). |
| RF-SY-43 Estados mínimos | ❌ | `EstadoTransferencia` só `enviada/recebida/cancelada` (`models/enums.py:55-61`) — faltam `rascunho`, `divergente`, `expirada`. |
| RF-SY-44 Saída/recebimento separados | ✅ | `registrar_saida`/`confirmar_recebimento` separados e auditáveis. |
| RF-SY-45 Divergência com ocorrência | ❌ | Inexistente. |
| RF-SY-46 Cancelamento antes do recebimento | ⚠️ | Guarda de estado existe; sem evento compensatório auditado. |
| RF-SY-47 Expiração em 7 dias com pendência | ❌ | Inexistente. |
| RF-SY-48 Idempotência de reenvio | ⚠️ | Guarda de estado impede dupla aplicação, mas não devolve resultado anterior. |
| RF-SY-49 Relatório de idade/estado | ❌ | Inexistente. |
| RF-SY-50/51 Meta 95% em 60 s / estimativa de backlog | ❌ | `defasagem()` existe, mas sem SLA medido ou taxa de processamento. |
| RF-SY-52 Sync nunca bloqueia venda/caixa | ✅ | Sync roda em background; falha nunca lança para a operação. |
| RF-SY-53 Defasagem por filial e direção | ⚠️ | Por filial ✅; por direção (subida/descida) ❌. |

### 3.6 Licenciamento, modo leitura, módulos (RF-ML / gating)

| RF | Status | Evidência |
| --- | --- | --- |
| Modo leitura (v3.3) | ✅ | Middleware `main.py:349-371`, paths permitidos `:130-141`, estado em `licensa_service.ESTADO`. |
| RF-ML-01..05 (v3.3) | ✅ | Licenciamento/fingerprint/janela/offline/diagnóstico preservados. |
| RF-ML-06 Permissões `FISCAL_CONSULTAR/CANCELAR/INUTILIZAR` | ❌/⛔ | Nenhuma ocorrência no repo; `NivelAcesso` só admin/gerente/operador/caixa (`models/enums.py:23-28`). Depende de D-P4. |
| RF-ML-07 Consulta/download de XML/DANFE em modo leitura | ❌/⛔ | Não há rota de XML/DANFE em `api/fiscal.py:33-133`; são GET, portanto **já passariam** no middleware, mas o endpoint não existe. |
| RF-ML-08 Cancelamento/inutilização excepcional | ❌/⛔ | Rotas `POST .../cancelar` existem, mas bloqueadas em modo leitura e sem permissão específica. |
| RF-ML-09/10 Fechamento de caixa excepcional | ❌/⛔ | Bloqueado em modo leitura; depende de D-FISC-01. |
| D-P7 Matriz canônica de módulos | ⛔ | Gating usa **prefixos de rota do v3.0** (`gating.py:35-55`), desligado por padrão (`config.py:75`, `gating_modulos=False`), e `MODULOS_HABILITADOS` vem de `entitlements.modulos` (`licensa_service.py:557-571`). IDs canônicos/distribuição por plano não aprovados. |

---

## 4. Mapeamento cruzado com a varredura anterior

| Achado (varredura 06/12) | Correspondência no PRD v3.4 | Situação |
| --- | --- | --- |
| **R01** — credencial `neondb_owner` embutida no pacote do servidor | RF-INST-10/11, RF-SG-01/03, RF-LAN-19 | ❌ Não corrigido. Exige decisão (trocar por role de menor privilégio por instalação). |
| **R02** — `PRINTGEST_ENV=local` neutraliza `validar_producao()` | RF-INST-14, RF-SG-02 | ❌ Não corrigido; mitigado pelo primeiro acesso do admin no template efetivo. |
| **R03** — default `env=dev` no código | RF-INST-14 | ❌ Não corrigido. |
| **R04** — `/v1/auth/primeiro-acesso` público | RF-LAN-15/20, RF-API-05 | ❌ Não corrigido. Exige token de convite/confirmação de posse. |
| **R05** — rotas de licença públicas | RF-LAN-20, RF-API-05 | ❌ Não corrigido. Motivação original: ativação precede login. |
| **R06-prod** — bind `0.0.0.0` sem firewall | RF-FW-01..04, RF-LAN-05 | ❌ Não corrigido. Default é fail-closed, mas quem liga em rede não tem restrição de origem. |
| **R07** — sem rate limit de entrada | **RF-LAN-21** | ❌ Não corrigido. Os `429` do código são só tratamento de resposta do RedGest. |
| **R08** — `/docs`, `/redoc`, `/openapi.json` públicos | RF-LAN-20, RF-API-05 | ❌ Não corrigido. |
| **R09b** — daemon sem serviço Windows/autostart | **RF-NF-06**, RF-INST-02/09, RF-LAN-39 | ❌ Não corrigido. Sobrevive ao fechamento do desktop, mas não volta no boot. |
| **R10** — token de sessão em claro no disco | **RF-LAN-19**, RF-INST-11 | ✅ **Corrigido em 07/12** — payload cifrado com DPAPI + migração do formato legado (§9). |
| **R11** — estação ↔ servidor sem TLS | **RF-LAN-02/03**, RF-FW-10 | ✅ **Corrigido em 08/12** — transporte, validação/pinning e distribuição pelo instalador (§10). Falta apenas validação em máquina Windows real. |
| **R12** — sem firewall/isolamento de porta | **RF-FW-01..15** | ⚠️ **Parcial em 08/12** — regra privada idempotente no instalador; falta elevacao/prova no piloto e RF-FW-05/09/10/11. |
| **F02** — `registrar_estacao` sem chamador | **RF-LAN-16**, RF-NF-07 | ✅ **Corrigido em 07/12** — estação registra-se no login/restauração com UUID local estável (§9). |
| **F04** — `QSettings` precede `.env` | **RF-LAN-13/14**, RF-FW-11 | ✅ **Corrigido em 07/12** — `.env` do instalador vence até escolha explícita na tela (§9). |

**Qualificação obrigatória:** F02, F04, R10 e R11 foram corrigidos (§9/§10); R12 está parcial (regra criada, elevacao pendente). **R01, R04, R05, R07, R08, R09b e R06-prod permanecem não corrigidos** e continuam sendo riscos de producao/segurança que exigem decisão explicita antes de qualquer alteração. Nenhum SQL ou segredo foi tocado.

---

## 5. Decisões "Pendente de validação" (não implementáveis sem aprovação)

Conforme §12 do PRD, com responsável e prazo:

| ID | Decisão | Proposta v3.4 | Responsável | Prazo | Impacto no código |
| --- | --- | --- | --- | --- | --- |
| **D-P3** | Janela offline | Mínimo 72 h conforme contrato RedGest | Produto + RedGest | Antes do P0b | Já implementado via entitlements; confirmar número contratual. |
| **D-P4** | Ações fiscais em modo leitura | Consulta sempre; cancelamento/inutilização só com permissão excepcional | Responsável fiscal/jurídico + Produto | Antes do P3 | Bloqueia RF-ML-06..08. |
| **D-P5** | Sync por estado de licença | Preservar eventos; subida permitida com entitlement | (contrato RedGest) | — | Política a confirmar e testar por estado. |
| **D-P7** | Matriz de módulos | IDs canônicos, dependências e planos | Produto + Comercial + Engenharia | Antes do P3 | Bloqueia gating em produção. |
| **D-P8** | Desativação pelo cliente | Fora da v3.4 | Produto + RedGest | Versão futura | Nada a implementar. |
| **D-F1** | Transporte entre filiais | Direct-to-Neon com RLS permanece proposta; relay exige decisão | Arquitetura + Segurança | Antes do P5 | Define se a DLQ fala com Neon ou relay. |
| **D-F2** | CNPJs por filial | CNPJs distintos da mesma raiz, sujeito ao contrato RedGest | Comercial + RedGest | Antes do P4 | Afeta identidade/tenant. |
| **D-M1** | Mobile de gestão | Fora do escopo; tablets como estações LAN | Produto | Antes do roadmap | Define tecnologia do cliente tablet (RF-NF-09). |
| **D-LAN-01** | Porta da API | TCP **8765** proposto (hoje 8000) | Engenharia | Antes do instalador | Três pontos: `config.py:12`, `api.py:19`, `PrintGest.iss:102`. |
| **D-LAN-02** | Certificado LAN | Provisionamento e confiança p/ desktop/tablet | Segurança + Engenharia | Antes do piloto | Bloqueia RF-LAN-02/03. |
| **D-INST-01** | Linux | Fora do primeiro release | Produto + Engenharia | Revisão futura | Nada a implementar agora. |
| **D-FISC-01** | Fechamento de caixa em modo leitura | Não liberar até decisão do Financeiro | Financeiro + Produto | Antes do aceite fiscal | Bloqueia RF-ML-09/10. |

---

## 6. Decisões que exigem o usuário antes de qualquer implementação

**Status em 07/12/2026:** itens 1, 2, 4, 5 e 7 respondidos (ver "Decisões do usuário" no início); item 3 em elaboração (`docs/decisao-D-LAN-02.md`); **item 6 permanece em aberto**.

Sete pontos precisavam de resposta explícita para destravar o trabalho:

1. ~~**D-ESTRUTURAL:** manter Neon ou migrar para PostgreSQL local?~~ **Resolvido: manter Neon.** Waiver das RF-DB-01/02 e do critério §10.1.2 registrado no início.
2. ~~**D-LAN-01:** porta 8765 ou 8000?~~ **Resolvido: 8765.**
3. **D-LAN-02:** estratégia de certificado TLS na LAN — **proposta elaborada** em `docs/decisao-D-LAN-02.md`, aguardando aprovação da opção recomendada.
4. ~~**D-P4 / D-FISC-01:** ações excepcionais em modo leitura.~~ **Resolvido: adiado para atualizações futuras** — nada muda agora.
5. ~~**D-P7:** IDs canônicos, dependências e planos.~~ **Parcialmente resolvido:** IDs aprovados; dependências/distribuição por plano/`backup_nuvem`/limites seguem pendentes de validação comercial.
6. **D-F1 / D-F2: EM ABERTO.** Confirmar transporte da sincronização (direct-to-Neon com RLS × relay) e se filiais podem ter CNPJs distintos da mesma raiz. **Bloqueia o detalhamento de P5.**
7. ~~**Riscos não corrigidos:** quais e em que ordem?~~ **Resolvido:** ordem literal do arquivo de varredura, registrada no início. Autorização para alterar cada um ainda é necessária no momento da execução (ver §4).

**Nota sobre a release beta (informação do usuário, 07/12):** a próxima release será **beta** e, por decisão de produto, **não deve emitir notificação de atualização**. O código já implementa esse comportamento em `desktop/printgest/core/atualizacao.py:120-138`: `verificar()` suprime o banner quando `manifesto["tipo"]` está em `_TIPOS_NAO_NOTIFICAR` (`beta`/`alpha`), ainda que a versão seja maior (a comparação `_tupla_versao` ignora sufixos, `:65-75`). Portanto **publicar a release como beta é suficiente**; nenhuma alteração de código é necessária para suprimir a notificação. A promoção a `release` é que passa a notificar. Isso deve ser preservado no plano de release e verificado com `scripts/validar_versao.py` e pelo manifesto (`tipo: beta`).

---

## 7. Plano de implementação proposto (condicionado às decisões)

**Nada foi implementado ainda.** A execução começa só após a aprovação da D-LAN-02 (item 3) e das decisões D-F1/D-F2 (item 6). Sequência sugerida, alinhada ao roadmap §13:

| Ordem | Fase | Trabalho estimado | Pré-requisito |
| --- | --- | --- | --- |
| 0 | Decisões em aberto | Aprovar opção da D-LAN-02; responder D-F1/D-F2 | — |
| 1 | **P4.1 — comunicação LAN** | TLS local + validação de certificado (RF-LAN-02/03) **conforme D-LAN-02 aprovada**; porta 8765; `/api/v1` + health versionado + envelope de erros (RF-LAN-41..43/API-01..07); heartbeat/presença (RF-LAN-28..32); retry 3× com backoff (RF-LAN-22..27); idempotência em escrita (RF-LAN-07/24); registro de estação com `tipo` (RF-LAN-16); descoberta manual/mDNS (RF-LAN-11..13) | D-LAN-02 aprovada; D-LAN-01 ✅ 8765; D-ESTRUTURAL ✅ Neon |
| 2 | **P4.2 — firewall e instaladores** | Regra de firewall privada idempotente na TCP 8765 (RF-FW), instaladores separados servidor/estação (RF-INST-01), Program Files/ProgramData (RF-INST-06..08), serviço Windows + autostart (RF-NF-06), segredos no cofre (RF-INST-10/11), backup antes de migration (RF-INST-19), reparo/desinstalação (RF-INST-25..30) | D-LAN-02; autorização para R01/R02/R03 |
| 3 | **P5 — sincronização/DLQ** | Campos do evento (RF-SY-08), constraint única `(filial_id, seq)` + seq atômico (RF-SY-09..11), cursor por filial + detecção de lacuna (RF-SY-13/34), tabela `sync_dead_letter` com retry 1/2/5/15/30/60 min e 10 tentativas (RF-SY-20..24), replay auditado (RF-SY-31..35), painel de sync/DLQ (RF-SY-27, §9.4) | **D-F1 e D-F2 em aberto** |
| 4 | Complementos operacionais | Limiares de disco (RF-DB-06..10), validação/agendamento/restore de backup (RF-BK-01/06..14), transferência com estados completos (RF-SY-43..49) | Independente, mas após P1/P2 |
| 5 | Validação final | Critérios de aceite §10 e checklist §14 — **com a ressalva do waiver**: §10.1.2 ("desligar a internet não interrompe operação") não é atendível com Neon operacional e deve ser substituído por critério de degradação graceful (fila local + retomada) | Todas as fases |

### 7.1 Fila de correção dos achados (ordem definida pelo usuário)

Seguir a ordem literal em que os achados aparecem em `docs/varredura-conexao-servidor-estacao.md` (§4, depois §5):

| # | Achado | RF correspondente | Natureza |
| --- | --- | --- | --- |
| 1 | **F02** — `registrar_estacao` sem chamador | RF-LAN-16, RF-NF-07 | produto (fingerprint/política de re-registro) |
| 2 | **F04** — `QSettings` precede `.env` | RF-LAN-13/14, RF-FW-11 | produto (precedência da configuração) |
| 3 | **R10** — token em claro no disco | RF-LAN-19, RF-INST-11 | segurança (cliente) |
| 4 | **R11** — sem TLS estação ↔ servidor | RF-LAN-02/03, RF-FW-10 | segurança — ✅ corrigido em 08/12 (transporte, pin e instalador) |
| 5 | **R12** — sem firewall/isolamento de porta | RF-FW-01..15 | segurança — ⚠️ regra implementada; falta elevacao no piloto |
| 6 | **R01** — credencial `neondb_owner` no pacote | RF-INST-10/11, RF-SG-01/03 | segurança (depende de role por instalação) |
| 7 | **R02** — `PRINTGEST_ENV=local` desliga `validar_producao()` | RF-INST-14, RF-SG-02 | segurança/configuração |
| 8 | **R03** — default `env=dev` | RF-INST-14 | segurança/configuração |
| 9 | **R04** — `/v1/auth/primeiro-acesso` público | RF-LAN-15/20, RF-API-05 | segurança (token de convite) |
| 10 | **R05** — rotas de licença públicas | RF-LAN-20, RF-API-05 | segurança |
| 11 | **R08** — `/docs`/`/redoc`/`/openapi.json` públicos | RF-LAN-20, RF-API-05 | segurança |
| 12 | **R06-prod** — `0.0.0.0` sem firewall | RF-FW-01..04, RF-LAN-05 | segurança |
| 13 | **R07** — sem rate limit de entrada | RF-LAN-21 | segurança |
| 14 | **R09b** — daemon sem serviço/autostart | RF-NF-06, RF-INST-02/09 | operação |

> Cada item da fila ainda exige autorização explícita no momento da execução — a ordem foi definida, mas isso não é autorização para alterar código de segurança.

**Nota de release:** a release beta **não dispara notificação de atualização** (comportamento já implementado, §6). Isso é adequado para piloto controlado; a promoção para release estável deve passar pelos critérios de aceite §10 antes de virar banner para os clientes.

---

## 8. Limites e estado do repositório

- **Não executado:** SQL no Neon (inclusive branches de backup), APIs externas destrutivas, criação de tag/release, publicação de manifesto. Código foi alterado apenas nas correções de §9 e §10.
- **Não reproduzido:** nenhuma credencial de `installer/env.instalacao`, nenhuma URL completa de banco, nenhum segredo.
- **Estado do git:** `main` local = remoto em `baaaa5f`. Working tree com `.opencode/agents/orquestrador.md` modificado, 8 arquivos de diagnóstico untracked, 2 documentos novos (`docs/analise_prd_v3.4.md`, `docs/decisao-D-LAN-02.md`) e as correções de §9 — **nada commitado**.
- **Documento de origem:** PRD v3.4.0 lido integralmente (seções 0–16 + Anexo Histórico A), com precedência normativa da seção v3.4 sobre o anexo v3.3.
- **Próximo passo:** piloto na gráfica real (§11), com elevacao administrativa para a regra de firewall; depois a fila segue em R01 → R02 → R03 → R04 → R05 → R08 → R06-prod → R07 → R09b.

---

## 9. Correções executadas em 07/12/2026 (fila R, primeiros três itens)

Autorização do usuário: "Começar pela fila R, na ordem dada". Executados **F02 → F04 → R10**; a fila **parou em R11** (depende da aprovação da D-LAN-02).

### F02 — registro de estação

- Novo módulo `desktop/printgest/core/estacao.py`: identificador UUIDv4 persistido em `~/.printgest/estacao.id` (permissão `0600` quando aplicável), nome amigável = hostname, `registrar()` best-effort nunca lança.
- Política de produto adotada: **re-registro idempotente a cada login e a cada restauração de sessão**; o backend reconhece o mesmo fingerprint e atualiza `ultimo_acesso`; 409 de limite só gera log, não bloqueia login; **somente modo estação** se registra (a máquina servidora não consome vaga do próprio plano).
- Integração em `desktop/printgest/main.py` (`_pos_login` e `_sessao_validada`) via `rodar()`, sem bloquear a UI.
- Testes: `desktop/tests/test_estacao.py` (estabilidade do UUID, re-registro, falha de limite).

### F04 — precedência do endereço

- `desktop/printgest/ui/conexao.py`: nova chave `servidor/endereco_escolhido_pelo_usuario`. O `.env` gravado pelo instalador vence o `QSettings` legado **até** o usuário escolher explicitamente um endereço na tela; essa escolha passa a prevalecer (RF-LAN-14).
- Testes atualizados em `desktop/tests/test_conexao.py`: env vence QSettings antigo; escolha explícita vence env; marcador persistido ao conectar.

### R10 — token cifrado no disco

- Novo módulo `desktop/printgest/core/cofre_local.py`: `CryptProtectData`/`CryptUnprotectData` (DPAPI do Windows, escopo de usuário, `CRYPTPROTECT_UI_FORBIDDEN`); fallback identidade apenas em dev/CI (sem DPAPI).
- `desktop/printgest/core/sessao.py`: arquivo passa a ter `{"versao": 2, "protegido": bool, "dados": base64}`; **migra automaticamente** o formato antigo (token em claro) na primeira leitura válida; mantém hash de integridade, checagem de boot e limpeza em 401.
- Testes reescritos em `desktop/tests/test_sessao.py` com um "DPAPI falso" reversível: token ausente do arquivo, migração do legado e rejeição de blob cifrado fora do Windows.

### Validação

- Foco: `24 passed`.
- Suíte completa do desktop: **668 passed, 4 xfailed** (`QT_QPA_PLATFORM=offscreen`, `desktop\.venv\Scripts\python.exe`).
- Nenhum teste de backend, nenhum SQL e nenhuma API externa foram executados nesta etapa.

### Não executado / pendente

- R11 — transporte implementado em 08/12 (§10); distribuição do certificado/pin pelo instalador segue pendente.
- R12 — regra de firewall implementada no instalador (⚠️ elevacao pendente); R01, R02, R03, R04, R05, R08, R06-prod, R07 e R09b — na fila, sem alteração.
- Mudança da porta para 8765 — aprovada, mas implementação reservada para P4.1 (coordenada com firewall/cliente).

---

## 10. R11 — TLS local e validação no cliente (08/12/2026)

**Decisão aplicada:** Opção A da D-LAN-02 (certificado autoassinado por instalação + pin), interpretando "Prossiga" como aprovação da recomendação.

### No servidor

- Novo `backend/app/core/tls_local.py`: gera certificado autoassinado (RSA 2048, 825 dias) com SAN contendo hostname, `localhost`, `127.0.0.1` e IP LAN detectado; reaproveita o certificado enquanto restarem mais de 30 dias; expõe o **pin = SHA-256 do DER** (público).
- `backend/requirements.txt`: `cryptography==43.*` passa a dependência de execução.
- `backend/app/core/config.py`: novos `tls_habilitado` (default `false` para dev/CI) e `tls_diretorio`.
- `backend/run_server.py`: quando habilitado, provisiona o certificado e passa `ssl_certfile`/`ssl_keyfile` ao `uvicorn.run`.
- `backend/app/main.py`: `/health` passa a informar `api_version` e, com TLS ativo, `tls_pin` (RF-LAN-42, parcial — min/max de cliente seguem para P4.1).
- CLI `PrintGestAPI.exe --gerar-certificado=<arquivo>`: escreve caminho do certificado e pin, permitindo provisionamento determinístico pelo instalador sem tocar no banco.

### No cliente

- Novo `desktop/printgest/core/tls_cliente.py`: monta contexto TLS **fail-closed** — `CERT_REQUIRED`, `check_hostname=True`, confia somente no certificado entregue (`PRINTGEST_TLS_CERT`) e valida o pin (`PRINTGEST_TLS_PIN`, SHA-256 do DER). Arquivo ausente ou pin divergente levanta exceção; **não há `verify=False` em nenhum caminho**.
- `desktop/printgest/core/api.py`: `_novo_cliente` passa o contexto; `base_url_padrao` prefixa `https://` quando `PRINTGEST_TLS=true`; `testar_comunicacao` marca `ultimo_erro_tls`.
- `desktop/printgest/ui/conexao.py`: normalização usa o mesmo esquema e exibe mensagem específica de certificado inválido (RF-LAN-27); esquema explícito no endereço nunca é sobrescrito.

### Validação e limites

- Backend: `backend/tests/test_tls_local.py` — geração, SAN, estabilidade do pin e reaproveitamento. **1 passed.**
- Desktop: `desktop/tests/test_tls_cliente.py` (fail-closed), `test_conexao.py` (https quando TLS ligado). Suíte completa: **674 passed, 4 xfailed**.
- A suíte **completa** do backend não pôde rodar aqui: exige PostgreSQL local (`psycopg.errors.ConnectionTimeout`). Nenhum teste de backend com banco foi alterado por esta etapa.
### Distribuição pelo instalador (conclusão de R11)

- `scripts/empacotar.ps1`: template do servidor passa a conter `PRINTGEST_TLS=true`.
- `installer/PrintGest.iss`:
  - **Servidor:** `GarantirLinhaEnv` grava `PRINTGEST_TLS=true` e `PRINTGEST_TLS_DIRETORIO` dentro da pasta do aplicativo; o CLI `--gerar-certificado` é executado e o certificado público é copiado para `PrintGestAPI\servidor.crt`, com o pin em `tls_pin.txt`. O diretório é preservado na atualização para **não trocar o pin** e quebrar estações.
  - **Estação:** o wizard pede o certificado público do servidor e o PIN SHA-256 (64 hex); copia o `.crt` para `PrintGest\servidor.crt` e grava `PRINTGEST_TLS`, `PRINTGEST_TLS_CERT` e `PRINTGEST_TLS_PIN` no `.env`. Sem certificado/PIN, a instalação com TLS aborta com mensagem — nunca cai para HTTP.
  - Falha no provisionamento do servidor é explícita (MsgBox + log), não silenciosa.
- `scripts/validar_regra_instalador.ps1`: novas asserções para as variáveis TLS, os campos do wizard e o CLI; `[Code]` compila com ISCC.

**Validação da distribuição:** validador do instalador **OK** (inclusive compilação do `[Code]`); CLI testado localmente (2 linhas, pin de 64 hex).

**Ressalva final:** R11 está corrigido em código, mas a validação final ainda depende de um teste em **máquina Windows real** (instalação limpa servidor + estação, HTTPS na porta configurada e certificado/pin distribuídos). Até esse teste, não promover a release de beta.

---

## 11. Homologação na gráfica real (4 computadores)

**Ambiente informado pelo usuário em 08/12/2026:** gráfica real com **4 computadores — 2 Windows 11 e 2 Windows 10**.

| Papel | Máquina | Observação |
| --- | --- | --- |
| Servidor da unidade | **1 dos Windows 10** (decisão do usuário) | API HTTPS na porta **8765**, certificado e pin gerados na instalação |
| Estação 1 | o outro Windows 10 | Wizard com endereço + certificado + PIN |
| Estações 2 e 3 | os 2 Windows 11 | Mesmo fluxo das estações |

**Internet intermitente:** consequência direta do waiver "manter Neon operacional" (decisão 1). O piloto deve medir **degradação e retomada** (fila/outbox local, sem duplicatas), não operação offline irrestrita.

### Pré-requisitos

1. Build com F02/F04/R10/R11 e R12, validador do instalador **OK** (inclusive compilação do `[Code]`).
2. Reserva DHCP sugerida para o IP do servidor (RF-LAN-10) — o instalador não mexe no roteador.
3. **Administrador local** para a regra de firewall. Como o instalador roda com `PrivilegesRequired=lowest`, se `netsh` falhar, executar no servidor:
   `netsh advfirewall firewall add rule name="PrintGest Local API" dir=in action=allow protocol=TCP localport=8765 profile=Private remoteip=LocalSubnet`
4. Copiar `PrintGestAPI\servidor.crt` e `tls_pin.txt` do servidor para as 3 estações (ou usar o caminho do arquivo no wizard).

### Checklist de aceite

| # | Cenário | Critério (PRD) | Resultado esperado |
| --- | --- | --- | --- |
| 1 | Instalação limpa no Win10 servidor | §10.3.1, RF-LAN-02, RF-FW-01/03/04 | HTTPS em `8765`, SAN com IP/hostname, regra `Private`/`LocalSubnet`, `/health` com `tls_pin`, sem segredo em log |
| 2 | Instalação nas 3 estações | RF-INST-15/16/17, RF-LAN-03 | Nenhuma instalação de banco/serviço na estação; nenhuma porta de entrada aberta; `.env` com `PRINTGEST_TLS=true`, `PRINTGEST_TLS_CERT`, `PRINTGEST_TLS_PIN` |
| 3 | Login + venda + caixa nas 3 estações | §10.1.1, RF-LAN-15/20 | Mesmo estado persistido no servidor; nenhuma escrita sem confirmação |
| 4 | Duas estações simultâneas (incluindo Win11) | §10.1.1 | Dados idênticos; sem duplicata após reconexão |
| 5 | Certificado inválido / PIN divergente | §10.1.8, RF-LAN-27 | Erro de segurança explícito, sem retry nem queda para HTTP |
| 6 | Internet intermitente (2 min fora) | waiver Neon + RF-SY-52 | Operação degrada com aviso; ao voltar, outbox retoma sem duplicar venda/caixa |
| 7 | Reinício do servidor Win10 | **R09b (não corrigido)** | **Limitação conhecida:** o daemon não volta sozinho; abrir o desktop no servidor para subi-lo. Registrar como achado do piloto, não como aceite. |
| 8 | Tablet na mesma Wi-Fi | §10.1.1, D-M1/RF-NF-09 | **Não disponível neste piloto** — não marcar como validado |

### Evidências a coletar

- Saída do validador do instalador e versão exata do pacote.
- `GET https://<ip>:8765/health` (sem token, sem segredo) com `api_version` e `tls_pin`.
- `netsh advfirewall firewall show rule name="PrintGest Local API"`.
- Prints do wizard de estação com o certificado/PIN preenchidos e da tela de conexão com TLS ativo.
- Horários de queda/retomada de internet e contagem de eventos no outbox antes/depois.

> Não promover a release de beta para estável sem os itens 1–6 aprovados e o item 7 tratado (R09b é o último da fila autorizada).
- **Ajuste em relação à proposta:** o pin implementado é SHA-256 do **certificado (DER)**, não SPKI — o cliente não tem `cryptography` e o pin de certificado atende ao mesmo objetivo de detectar substituição. O documento D-LAN-02 registra essa diferença.
