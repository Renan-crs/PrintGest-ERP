# PRD v0.5.52 — Centralização do sistema de notificações

> Status: **Publicado** em v0.5.52 (incremento seguinte ao refinamento de estoque)
> Escopo: apenas desktop (PySide6). **Sem backend, sem migration.**
> Motivação: havia avisos construídos de formas diferentes — banner de
> atualização (`widgets_atualizacao.py`), alerta de estoque crítico, banner de
> modo leitura e de tolerância na tela principal. Agora existe **um** sistema.

---

## 1. Componente compartilhado

Novo módulo `desktop/printgest/ui/notificacoes.py`:

| Peça | Papel |
|------|-------|
| `Severidade` | `info` / `atencao` / `erro` / `sucesso` (StrEnum) |
| `AcaoNotificacao` | Botão de ação: rótulo, callback, destaque, tooltip |
| `Notificacao` | Descrição declarativa: `chave`, título, mensagem, severidade, ações |
| `BannerNotificacao` | Renderiza um aviso com ações e botão fechar; `esconder` / `mostrar` / `esta_visivel` |
| `CentralNotificacoes` | Área única: `publicar`, `publicar_widget`, `remover`, `obter`, `tem`, `quantidade`, `limpar` |

Regras centrais:
- **Deduplicação por `chave`**: publicar de novo substitui o banner (sem pilha de avisos idênticos).
- **Não bloqueante**: ações são callbacks, fechamento é explícito; nenhum modal.
- `publicar_widget` acolhe banners legados já construídos (leitura/tolerância),
  preservando seus labels e `setVisible` — a API antiga continua válida.
- Acessibilidade: `accessibleName` no banner e nos botões, tooltips nas ações.

Tema: `QWidget#notificacao[severidade=...]`, `tituloNotificacao`,
`mensagemNotificacao`, `acaoNotificacao`, `btnFecharNotificacao` — reutiliza os
tokens de cor existentes (erro / atencao / sucesso / superfície).

## 2. Notificação de atualização migrada

`TelaPrincipal._mostrar_atualizacao` não cria mais um widget solto: publica uma
`Notificacao(chave="atualizacao")` na central com:
- título `Atualização disponível: PrintGest X.Y.Z`;
- melhorias (3 primeiras notas) e data;
- ações **Instalar atualização** (primária), **Ver atualização** e **Mais informações**.

Compatibilidade mantida: `_banner_atualizacao` aponta para o banner publicado,
então uma checagem manual reabre o aviso fechado (comportamento antigo).

O widget legado `NotificacaoAtualizacao` permanece disponível/ testado, mas não
é mais usado pela tela principal.

## 3. Alerta de estoque crítico migrado

`PaginaEstoqueConsulta` trocou o banner artesanal por uma `CentralNotificacoes`
local: publica `estoque-critico` (severidade `erro`, ação "Ver críticos") e
remove a notificação quando não há itens abaixo do mínimo. É o mesmo sistema,
com uma instância por página — a central global da tela principal é a outra.

## 4. Banners de leitura/tolerância na mesma área

`_banner_leitura` e `_banner_tol` são registrados via `publicar_widget` na
central da tela principal. Seus controls (`_lbl_tol`, `_barra_tol`) e métodos
(`_sincronizar_modo_leitura`, `_atualizar_tolerancia`) seguem intactos.

---

## Validação

| Suíte | Resultado |
|-------|-----------|
| `test_notificacoes.py` (novo) | 7 passed |
| `test_atualizacao.py` + `test_banner_leitura.py` + `test_tela_principal.py` + `test_estoque.py` | 80 passed |
| Desktop completa | **597 passed, 4 xfailed** |
| `ruff format` / `ruff check --select F,E9` | limpo |

## Arquivos alterados / novos

- **novo** `desktop/printgest/ui/notificacoes.py`
- **novo** `desktop/tests/test_notificacoes.py`
- `desktop/printgest/ui/tela_principal.py`
- `desktop/printgest/ui/modulos/estoque.py`
- `desktop/printgest/ui/theme.py`
- `desktop/tests/test_atualizacao.py`
- `desktop/tests/test_estoque.py`
