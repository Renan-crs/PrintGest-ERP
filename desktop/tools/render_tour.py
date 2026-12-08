"""Renderiza o tutorial (Product Tour) para PNG — conferência visual do F0.

Gera três arquivos (sufixo `_preview.png`, já ignorado pelo git):
- `dashboard_tour_preview.png`        — a tela com o anel de luz no botão real;
- `tour_balao_preview.png`            — o balão flutuante sozinho;
- `dashboard_tour_completo_preview.png` — os dois juntos (o balão é outra janela).

O balão é top-level: `janela.grab()` não o inclui — por isso o compose é
feito à mão, com o balão desenhado na posição global em que ele está.
"""

from __future__ import annotations

import os
import sys
from datetime import date, timedelta
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import httpx
from PySide6.QtCore import QTimer
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from printgest.core.api import Api
from printgest.ui.tela_principal import TelaPrincipal
from printgest.ui.theme import aplicar_theme
from printgest.ui.tour import TourController
from printgest.ui.tour.controlador import TOUR_EXEMPLO

HOJE = date.today()


def resumo(dias: int = 7) -> dict:
    return {
        "filial_nome": "Filial Matriz",
        "vendas_hoje_qtd": 7,
        "vendas_hoje_valor": "112.40",
        "vendas_ontem_qtd": 5,
        "vendas_ontem_valor": "88.20",
        "projetos_em_producao": 3,
        "projetos_atrasados": 1,
        "a_receber_vence_hoje": "150.00",
        "a_receber_atrasado": "40.50",
        "estoque_abaixo_minimo": 4,
        "entregas_hoje": [
            {
                "os_id": 1,
                "numero": "OS-001",
                "cliente_nome": "Ana Souza",
                "servico": "Impressao de cartoes",
                "prazo": HOJE.isoformat(),
                "status": "producao",
                "atrasada": False,
            }
        ],
        "vendas_7_dias": [
            {
                "data": (HOJE - timedelta(days=i)).isoformat(),
                "valor": f"{i * 40 + 55}.00",
            }
            for i in range(dias)
        ],
        "faturamento_previsto": [
            {
                "data": (HOJE + timedelta(days=i)).isoformat(),
                "valor": f"{i * 33 + 20}.00",
            }
            for i in range(dias)
        ],
    }


def handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/v1/dashboard/resumo":
        return httpx.Response(200, json={"data": resumo()})
    if request.url.path == "/v1/licenca":
        return httpx.Response(
            200, json={"data": {"status": "ativa", "modo_leitura": False}}
        )
    if request.url.path == "/health":
        return httpx.Response(200, json={"status": "ok"})
    return httpx.Response(404, json={"detail": "x"})


def main() -> None:
    app = QApplication(sys.argv)
    aplicar_theme(app)
    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(handler))
    api.autenticar(
        {
            "token": "tok",
            "usuario": {
                "id": 1,
                "nome": "Ana",
                "login": "ana",
                "nivel_acesso": "admin",
            },
        }
    )
    tela = TelaPrincipal(api, usuario=api.usuario, base_url="127.0.0.1:8765")
    tela.resize(1440, 900)
    tela.show()

    raiz = Path(__file__).resolve().parents[1]

    def capturar() -> None:
        tour = TourController(tela, TOUR_EXEMPLO, parent=tela)
        tour.iniciar()
        # Deixa o controlador posicionar anel + balão.
        for _ in range(6):
            app.processEvents()
        tour._tick()

        tela.grab().save(str(raiz / "dashboard_tour_preview.png"))
        balao = tour._balao
        balao.grab().save(str(raiz / "tour_balao_preview.png"))

        # Compose: tela + balão na posição global em que ele está.
        base = tela.grab()
        quadro = base.copy()
        pintor = QPainter(quadro)
        pintor.drawPixmap(balao.x() - tela.x(), balao.y() - tela.y(), balao.grab())
        pintor.end()
        quadro.save(str(raiz / "dashboard_tour_completo_preview.png"))

        print(f"anel em: {tour._spotlight.rect_alvo()}")
        print(f"balao em: {balao.x()},{balao.y()} {balao.width()}x{balao.height()}")
        print(f"salvo: {raiz / 'dashboard_tour_completo_preview.png'}")
        app.quit()

    QTimer.singleShot(1600, capturar)
    app.exec()


if __name__ == "__main__":
    main()
