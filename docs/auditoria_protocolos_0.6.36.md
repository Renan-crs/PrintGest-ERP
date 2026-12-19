# Auditoria por protocolos — PrintGest 0.6.36

Fonte dos protocolos: `C:\Compart\Gerenciamento\Projetos\Protocolo`.
Execução: auditoria somente leitura com 4 frentes paralelas (nenhum arquivo
alterado durante a análise). Protocolos aplicados:

| Grupo | Protocolos | Foco |
|---|---|---|
| Estrutura | 1, 2, 6, 11 | código morto, duplicação, tipos, estado |
| Qualidade | 4, 5, 15, 17 | erros, camadas, observabilidade, produção |
| Segurança | 8, 9, 10, 13, 20 | credenciais, desktop↔backend, vulns, auth, headers |
| Resiliência | 19, 21, 23, 26 | backup/DR, testes, performance, APIs |

Protocolos não aplicados nesta rodada (web/JS/específicos de outro stack ou
fora do escopo): 3, 7, 18, 22, 24, 25, 27, 28, 29, 30, 31 e o índice 0.

Severidade: crítico > alto > médio > baixo. Achados “suspeita” exigem
confirmação em execução.

---

## Executivo

- **1 crítico de segurança**: `neon.ts` versionado com credenciais de
  produção em comentário (gestão de infraestrutura, não de app) — rotacionar
  e remover do histórico.
- **1 crítico de código**: `relatorios.py` usa `QApplication` sem importar no
  caminho do botão PDF → `NameError` ao clicar.
- Backend sólido nos eixos centrais: escopo multi-tenant consistente, sem SQL
  injection, handlers globais de erro com `request_id`, TLS fail-closed no
  cliente, soft delete + recuperação.
- Principais lacunas de operação: backup sem agendamento/offsite/PITR e sem
  restore testado; CI sem os testes do desktop nem cobertura; credenciais
  padrão em builds (`ENV=local` desativa o guard de produção).

---

## Segurança (protocolos 8, 9, 10, 13, 20)

### Crítico
| Achado | Local |
|---|---|
| Arquivo versionado contém credenciais com prefixo de chave de produção em comentário (valores omitidos aqui) | `neon.ts:59,64` |

Ação: revogar/rotacionar no provedor, remover do HEAD e do histórico
(`git filter-repo`), secret scan no CI.

### Alto
| Achado | Local |
|---|---|
| Backup `pg_dump` do banco inteiro (multi-tenant) acessível a admin de inquilino e gravado em pasta `users-modify` | `backend/app/services/backup_service.py:179-198`, `installer/PrintGest.iss:88` |
| Primeiro acesso legado sem código aceita senha de qualquer um que saiba o login | `backend/app/services/auth_service.py:159-164` |
| Cofre de ativação/Postgres em DPAPI de escopo de MÁQUINA (qualquer processo decifra) | `backend/app/core/cofre.py:34-35`, `cofre_maquina.py:12-18` |

### Médio (seleção)
- `admin123` como senha inicial + `ENV=local` no pacote desativando
  `validar_producao()` (`backend/app/core/config.py:56,187-214`,
  `scripts/empacotar.ps1:218`).
- DSN padrão com usuário/senha de fábrica (`config.py:31-33`).
- SSRF em teste de integração (`integracao_service.py:226-261`).
- `POST /v1/licenca/ativar` público sobrescreve licença existente;
  `GET /v1/licenca` sem auth expõe CNPJ/razão social (`api/licenca.py:27-33`).
- TTL de sessão 7 dias deslizante sem refresh/rotação (`config.py:49-52`).
- Pin TLS “opcional” no cliente quando cert/PIN ausentes (`tls_cliente.py:107-126`).
- TLS opcional no backend com bind `0.0.0.0` (`config.py:11,19`).
- Rate limit só por conta (sem IP) (`auth_service.py:62-80`).
- Senha mínima de 8 chars, PBKDF2 200k, sem MFA (`schemas/auth.py:20,44`).

### Baixo (seleção)
- HSTS/CSP/TrustedHost ausentes (`backend/app/main.py:544-552`).
- `X-Request-ID` do cliente ecoado sem validação (`main.py:540-545`).
- `sslmode=require` sem verificação no sync (`sync_service.py:113-119`).
- Logs do desktop em pasta `users-modify` (`installer/PrintGest.iss:90`).
- `.gitignore` sem `*.pem/*.key/.env.production` (`.gitignore:13-16`).
- Blocklist de extensão no upload de arte (`arte_service.py:36-75`).
- `taskkill` por PID da porta sem validar imagem (`daemon.py:151-181`).

**Positivos**: `tenants.criterio_filial` consistente; nenhuma SQL
injection; `require_nivel` por rota; cliente TLS sem `verify=False`; token do
desktop em DPAPI de usuário; senhas com PBKDF2.

---

## Código morto, duplicação e tipos (protocolos 1, 2, 6)

### Crítico
| Achado | Local |
|---|---|
| `QApplication` não importado no caminho do botão “PDF” (`_exportar_pdf`) → `NameError` | `desktop/printgest/ui/modulos/relatorios.py:547` |

### Alto
- `desktop/printgest/core/dominio.py` sombreado pelo pacote `dominio/`
  (módulo inalcançável; `FORMAS_PAGAMENTO` duplicado em
  `dominio/ordem_servico.py:15-22`).
- Desktop sem mypy (665 lacunas de anotação `ANN`); backend com 16 módulos em
  `ignore_errors` (`backend/pyproject.toml:25-44`).
- Toggle de formas de pagamento, cofre em arquivo e **baixa atômica de
  estoque** duplicados (esta última 3× em lógica crítica):
  `venda_service.py:266-277` ≡ `producao_service.py:143-154` ≡
  `transferencia_service.py:59-70`.
- Container de abas reimplementado 5× (`relatorios.py:67-75`,
  `estoque.py:1209-1217`, `financeiro.py:762-770`, `fiscal.py:584-592`,
  `configuracao.py:1171-1179`).

### Médio/baixo (seleção)
- ~35 funções/métodos sem chamador em produção (ex.
  `backend/app/services/backup_service.py:240`,
  `desktop/printgest/core/api.py:662,736,831,876,922`) — remover com cuidado
  (parte é usada só por testes).
- 3 imports mortos de `QColor` (`ativacao.py:30`, `relatorios.py:20`,
  `venda_balcao.py:21`); `global` sem atribuição em `tarefas.py:120`.
- `Any` onde caberia `object` em `shared/cnpj.py`; `criterio_filial(...) -> Any`.

---

## Estado e camadas (protocolos 5, 11)

### Alto
- `PaginaVendaBalcao` ~1.790 linhas e `PaginaOS` ~1.226 linhas concentram
  UI + validação + cálculo + API (`venda_balcao.py:727-2516`,
  `os.py:872-2097`).
- Token de sessão em duas fontes de verdade (`Main._token` × `Api._token`).
- Estado de erro fragmentado no cliente HTTP (`ultimo_erro*` mutáveis).

### Médio
- Estado global mutável no serviço de licença (`licensa_service.py:107,116`).
- Regras de pagamento/totais da venda calculadas na UI em vez do domínio
  (`venda_balcao.py:1387-1461,2076-2094`).
- Fatores de precificação fixos na grade (`grade_itens.py:75-77`) enquanto o
  backend usa parâmetros da filial.

---

## Erros, observabilidade e produção (protocolos 4, 15, 17)

### Alto
- `sys.excepthook` chama `traceback.print_exception` em build `console=False`
  (stdout/stderr `None`) → pode falhar antes do `QMessageBox`
  (`desktop/printgest/main.py:120`).
- `PRINTGEST_ENV=local` no pacote desativa o fail-fast de defaults de
  produção (`scripts/empacotar.ps1:218`, `config.py:194-195`).
- Bypass de licença por variável de ambiente sem gate de build
  (`main.py:71-79`, `config.py:140`).

### Médio (seleção)
- Exceções silenciosas sem log: `fiscal_service.py:206,224`,
  `sync_service.py:189-193`, `cofre_integracoes.py:42`, `cofre_sync.py:41`,
  `os.py:1339,1438`.
- Desktop não propaga `X-Request-ID` (`api.py:1309-1311`).
- Logs não estruturados; sem agregador/alerta (on-premise, parcialmente aceitável).
- `debug_full.py:36` loga prefixo da DSN (pode conter senha).
- Scripts de diagnóstico versionados (`debug_full.py`,
  `backend/inspect_db.py`, `queryex`, `auditar_escopo_filial*.py`,
  `medir_*.py`); clutter de release na raiz (`BUILD_INFO.txt`,
  `FINAL_SUMMARY.md`, `CI_STATUS_v0.5.51.md`).
- `schema.sql` defasado em relação às migrations.
- Requirements com wildcard, sem lockfile/SBOM; CI sem `pip-audit`, gitleaks
  ou testes do desktop (`.github/workflows/ci.yml`).

---

## Resiliência, testes e performance (protocolos 19, 21, 23, 26)

### Crítico
- **Backup não agendado** (o `horario` é gravado e ignorado), no mesmo
  disco da app, sem WAL/PITR e com **restore nunca testado de verdade**
  (`backup_service.py:44,62,164-172`, `main.py:329-366`).
- Restore destrutivo sem dump de segurança antes do `DROP DATABASE`
  (`scripts/restore_postgres.ps1:41-47`).

### Alto
- Suíte desktop (~585 testes) fora do CI; sem cobertura nem gate
  (`.github/workflows/ci.yml:44-83`).
- Dumps sem checksum/criptografia, rotação apaga por mtime sem validar o
  novo, sem alerta de falha/idade; backup bloqueado em modo leitura
  (`backup_service.py:198,208-221,270-285`, `main.py:493-515`).
- Rede do desktop serializada numa única thread (`tarefas.py:58-63`);
  N+1 na abertura da OS (`os.py:2121-2136`); catálogos pedem 1000 e o
  backend corta em 200 (`crud_factory.py:159`).
- Paginação em memória no estoque (`estoque_service.py:428-457`); N+1 no
  relatório de vendas do dia (`relatorios_service.py:375,399`).

### Médio (seção)
- Sync com 1 INSERT por evento pela WAN; `COUNT(*)`+offset em toda lista;
  busca `ILIKE '%termo%'` sem índice trigram; sem gzip; sem cache HTTP;
  índices ausentes para dashboard/kardex; retries fixos sem jitter no desktop;
  cancelamento não cancela a requisição.

**Positivos**: transações consistentes nos fluxos críticos; timeouts em
chamadas externas; retry/backoff na licença e no sync; eager loading nos
pontos quentes.

---

## Quick wins (maior retorno, menor risco)

1. Importar `QApplication` em `relatorios.py` (corrige o PDF).
2. Rotacionar/remover `neon.ts` + secret scan no CI.
3. Corrigir `ENV=local` do pacote e remover a DSN/senha padrão do template.
4. `sys.excepthook` com `traceback` protegido.
5. Remover `core/dominio.py` sombreado e imports `QColor` mortos.
6. Logar as exceções silenciosas listadas.
7. Agendar `pg_dump` + alerta + cópia externa com SHA-256; teste de restore na CI.
8. Adicionar a suíte desktop e `--cov` à CI.
9. Alinhar catálogos: `limit=1000` do desktop × cap 200 do backend.
10. Extrair a baixa atômica de estoque para um helper único.

---

## Próximos passos sugeridos

- Corrigir o crítico de código e os quick wins 3–6 numa próxima versão.
- Rotação do `neon.ts` é operacional (janela do dono) e precede qualquer purge
  de histórico.
- Avaliar protocolos não aplicados (24, 28, 29) numa rodada web/dependências.
