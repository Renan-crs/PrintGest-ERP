"""Product Tour — tutorial passo a passo com balão flutuante.

O balão destaca **botões reais** da tela (não uma cópia): um anel de luz
(`TourSpotlight`) marca o widget alvo e um balão (`TourBalloon`) explica o
passo ao lado dele. O usuário continua usando o app de verdade — o clique no
botão destacado chega ao botão de verdade.

Organização:

- `ancoras.py`     — onde o balão aponta (âncoras `tourId`);
- `baloes.py`      — o anel de luz e o balão flutuante (janelas Qt);
- `controlador.py` — a máquina de passos que costura os dois.

**F0 (spike)**: motor mínimo, com o conteúdo do tour *hardcoded* em
`controlador.TOUR_EXEMPLO`. O conteúdo declarativo (JSON) é a fase F1 — o
motor já foi desenhado para aceitá-lo sem reescrita.
"""

from printgest.ui.tour.ancoras import (
    PROPRIEDADE,
    localizar,
    marcar,
    tour_id,
)
from printgest.ui.tour.baloes import TourBalloon, TourSpotlight
from printgest.ui.tour.controlador import Passo, TourController

__all__ = [
    "PROPRIEDADE",
    "Passo",
    "TourBalloon",
    "TourController",
    "TourSpotlight",
    "localizar",
    "marcar",
    "tour_id",
]
