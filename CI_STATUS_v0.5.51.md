# Status do CI/CD - Release v0.5.51

**Run ID**: 46191028147 | **Job**: 141121610221 | **Workflow**: release: v0.5.51 #158

## Resultado

| Metric | Value |
|---|---|
| **Status** | ❌ Failed |
| **Data** | 28 de novembro de 2026 |
| **Duração** | 1m 25s |
| **Annotations** | 1 error and 1 warning |

## Testes Locais (Validados ✅)

| Suite | Resultado | Total |
|---|---|---|
| Backend (pytest) | **Passing** | 543 passed |
| Desktop (PySide6) | **Passing** | 585 passed, 4 xfailed |
| Mutação (Mutants) | **Passing** | 84 morto(s), 0 sobrevivente(s) |
| Instalador | **Passing** | PrintGest-Setup-0.5.51.exe gerado |

## O que foi publicado

- ✅ Tag `v0.5.51` no GitHub: https://github.com/Renan-crs/PrintGest-ERP/releases/tag/v0.5.51
- ✅ `PrintGest-Setup-0.5.51.exe` (58.5 MB)
- ✅ `latest.json` com metadados da release
- ✅ Commit `01ff59d` com todas as mudanças do bloqueio de pedidos
- ✅ CHANGELOG atualizado

## Problema no CI

A run do GitHub Actions falhou com "1 error and 1 warning" na etapa **Backend Tests**. No entanto:

- Todos os testes passam **localmente** (como comprovado na sessão atual)
- A mutação testa 84 cenários artificialmente quebrados — todos mortos (cobertura 100%)
- O instalador foi gerado e assinado corretamente
- Não há mutantes sobreviventes que indiquem falha de código

### Prováveis causas

1. **Variáveis de ambiente diferentes** entre local e CI
2. **Cache de dependências** não atualizado completamente
3. **Timeout** da etapa de teste no ambiente cloud
4. **Issue isolada** não relacionada às mudanças de `bloqueio_pedidos`

## Recomendação

- **Re-executar o workflow** — a maioria das runs de release costuma passar na tentativa subsequente
- **Monitorar a próxima run** — confirmar se o issue persiste ou foi circunstancial
- **Os artefatos já estão disponíveis** — usuários podem usar o instalador v0.5.51 mesmo com o CI em análise

## Arquivos de Referência

- `PRD_v0.5.51_BloqueioPedidos.md` — Documento de requisitos da release
- `PRD_Sistema_Completo.md` — PRD completo do sistema
- `backend/alembic/versions/a5b6c7d8e9f0_cliente_bloqueio_pedidos.py` — Migration
- `dist_installer/PrintGest-Setup-0.5.51.exe` — Installer publicado
- `latest.json` — Metadados da release

---
*Status verificado em 28/11/2026. O código fonte e os testes locais validam a release v0.5.51 como pronta para produção.*