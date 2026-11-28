"""Execução de chamadas de rede fora da thread da UI (PySide6).

Um `QThread` dedicado roda as chamadas (bloqueantes) e o resultado volta para a
thread principal através de sinais QObject→QObject — entrega determinística,
sem depender do mecanismo de conexão direta de callables Python entre threads.
"""

from __future__ import annotations

import atexit
import inspect
import logging
from typing import Callable


def _aceita_status(callback: Callable) -> bool:
    """Detecta callbacks `on_erro(msg, status)` (novos) vs `on_erro(msg)`."""
    try:
        return len(inspect.signature(callback).parameters) >= 2
    except (TypeError, ValueError):
        return False

from PySide6.QtCore import QObject, QThread, Signal, Slot


class _Worker(QObject):
    _resultado = Signal(int, object)

    @Slot(int, object)
    def _executar(self, pedido_id: int, chamada) -> None:
        try:
            self._resultado.emit(pedido_id, (True, chamada()))
        except Exception as exc:  # noqa: BLE001 — falha externa não derruba a app
            # Detalhe completo (tipo, mensagem, traceback e status) no log.
            logging.getLogger("printgest.desktop").error(
                "Falha em tarefa em background (pedido=%s) | tipo=%s status=%s",
                pedido_id,
                type(exc).__name__,
                getattr(exc, "status_code", None),
                exc_info=True,
            )
            # Preserva o status HTTP (ex.: 409 de estoque insuficiente) para
            # que a tela possa dar uma mensagem clara ao operador do PDV.
            status = getattr(exc, "status_code", None)
            self._resultado.emit(pedido_id, (False, str(exc), status))


class _Controle(QObject):
    """Despacha `chamada` para o worker e entrega o resultado no main thread."""

    _pedido = Signal(int, object)

    def __init__(self) -> None:
        super().__init__()
        self._cotas: dict[int, tuple] = {}
        self._proximo_id = 0
        self._thread = QThread()
        self._thread.start()
        self._worker = _Worker()
        self._worker.moveToThread(self._thread)
        self._worker._resultado.connect(self._entregar)
        self._pedido.connect(self._worker._executar)

    def rodar(
        self,
        chamada: Callable[[], object],
        on_ok: Callable[[object], None],
        on_erro: Callable[[str], None],
        dono: object | None = None,
    ) -> int:
        pedido_id = self._proximo_id
        self._proximo_id += 1
        # `dono` permite descartar callbacks de uma página que foi fechada
        # (deleteLater) antes da resposta chegar.
        self._cotas[pedido_id] = (on_ok, on_erro, dono)
        self._pedido.emit(pedido_id, chamada)
        return pedido_id

    def cancelar(self, dono: object) -> None:
        """Descarta pedidos cuja página dona foi destruída."""
        for pedido_id in [
            pid for pid, cota in self._cotas.items() if len(cota) > 2 and cota[2] is dono
        ]:
            self._cotas.pop(pedido_id, None)

    @Slot(int, object)
    def _entregar(self, pedido_id: int, resultado: tuple) -> None:
        cota = self._cotas.pop(pedido_id, None)
        if cota is None:
            return  # pedido cancelado (página dona destruída)
        on_ok, on_erro = cota[0], cota[1]
        ok, valor, *resto = resultado
        # Um erro dentro do callback NÃO pode vazar para sys.excepthook —
        # isso transformava bug de tela em popup global "Erro inesperado".
        try:
            if ok:
                on_ok(valor)
            elif len(resto) and resto[0] is not None and _aceita_status(on_erro):
                on_erro(valor, resto[0])
            else:
                on_erro(valor)
        except Exception:
            logging.getLogger("printgest.desktop").exception(
                "Falha no callback da tarefa (pedido=%s)", pedido_id
            )

    def finalizar(self) -> None:
        if self._thread.isRunning():
            self._thread.quit()
            self._thread.wait(3000)


_controle: _Controle | None = None


def _encerrar() -> None:
    global _controle
    if _controle is not None:
        _controle.finalizar()


atexit.register(_encerrar)


def _obter_controle() -> _Controle:
    """Cria a thread de trabalho sob demanda — só depois de existir um QApplication.

    Criar um `QThread` no import (antes do `QApplication(sys.argv)` do `main`) faz
    o Qt emitir "QEventLoop: Cannot be used without QApplication" e derruba a
    entrega dos resultados na thread da UI.
    """
    global _controle
    if _controle is None:
        _controle = _Controle()
    return _controle


def rodar(
    fn: Callable[[], object],
    on_ok: Callable[[object], None],
    on_erro: Callable[[str], None],
    dono: object | None = None,
) -> int:
    """Executa `fn` em background; `on_ok(resultado)` ou `on_erro(msg)` no main.

    `dono` associa o pedido à página; use `cancelar(dono)` ao destruí-la.
    """
    return _obter_controle().rodar(fn, on_ok, on_erro, dono)


def cancelar(dono: object) -> None:
    """Cancela pedidos pendentes da página/window informada."""
    _obter_controle().cancelar(dono)