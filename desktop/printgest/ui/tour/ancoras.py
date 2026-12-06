"""Âncoras do tutorial — onde o balão aponta.

Uma âncora é identificada pela **propriedade dinâmica** `tourId`, e não pelo
`objectName` nem pelo texto do botão:

- `objectName` é token de **estilo** (o QSS casa por ele) e seus valores são
  genéricos e repetidos (`"titulo"`, `"card"`, `"acaoLinha"`, `"chaveRapida"`)
  — não identificam um botão;
- o texto é literal, em português, e muda junto com o produto — não serve de
  âncora.

A propriedade dinâmica não interfere no QSS (que casa por `objectName`) e ainda
pode ser filtrada por estilo (`QPushButton[tourId="..."]`), se um dia for
preciso.
"""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

#: Nome da propriedade dinâmica que marca um widget como âncora de tutorial.
PROPRIEDADE = "tourId"


def marcar(widget: QWidget, tour_id: str) -> QWidget:
    """Marca `widget` como âncora do tutorial. Devolve o próprio widget."""
    widget.setProperty(PROPRIEDADE, tour_id)
    return widget


def tour_id(widget: QWidget) -> str | None:
    """A âncora de `widget`, ou `None` se ele não for um alvo do tutorial."""
    valor = widget.property(PROPRIEDADE)
    if not valor:
        return None
    return str(valor)


def localizar(raiz: QWidget, tour_id: str) -> QWidget | None:
    """Primeiro widget **visível** com a âncora pedida, ou `None`.

    A busca é feita a cada passo (e a cada tique do controlador): um alvo pode
    ter sido recriado — é o caso das sub-abas, que derrubam e reconstroem a
    página — e o tutorial precisa acompanhar, não travar.
    """
    for widget in raiz.findChildren(QWidget):
        if widget.property(PROPRIEDADE) != tour_id:
            continue
        if not widget.isVisible():
            continue
        return widget
    return None


def ancoras_visiveis(raiz: QWidget) -> set[str]:
    """Todas as âncoras visíveis em `raiz` (diagnóstico e teste de integridade)."""
    return {
        str(widget.property(PROPRIEDADE))
        for widget in raiz.findChildren(QWidget)
        if widget.property(PROPRIEDADE) and widget.isVisible()
    }
