"""Instância única do desktop (0.6.46): mutex por sessão, sem Qt/Windows real."""

from __future__ import annotations

from printgest.core import instancia_unica


class _Kernel32Fake:
    """CreateMutexW controlado: erro 183 = já existe instância dona."""

    def __init__(self, erro: int = 0, handle: int = 1234):
        self.erro = erro
        self.handle = handle
        self.criados: list[str] = []
        self.fechados: list[int] = []

    def CreateMutexW(self, _seguranca, _dono, nome):
        self.criados.append(nome)
        return self.handle

    def GetLastError(self):
        return self.erro

    def CloseHandle(self, handle):
        self.fechados.append(handle)
        return True


def test_primeira_instancia_adquire_mutex_da_sessao():
    kernel32 = _Kernel32Fake(erro=0)
    try:
        assert instancia_unica.adquirir(_kernel32_injetado=kernel32) is True
        # Local\ = por sessão de logon, não global da máquina.
        assert kernel32.criados == [r"Local\PrintGestERP-Desktop"]
        assert kernel32.fechados == []  # handle vive com o processo
    finally:
        instancia_unica.liberar(_kernel32_injetado=kernel32)
    assert kernel32.fechados == [1234]


def test_segunda_instancia_detecta_e_sai():
    kernel32 = _Kernel32Fake(erro=183)  # ERROR_ALREADY_EXISTS
    assert instancia_unica.adquirir(_kernel32_injetado=kernel32) is False
    assert kernel32.fechados == [1234]  # não segura o mutex alheio


def test_falha_do_mutex_nao_bloqueia_abertura():
    kernel32 = _Kernel32Fake(erro=5, handle=0)  # CreateMutexW falhou
    assert instancia_unica.adquirir(_kernel32_injetado=kernel32) is True


def test_fora_do_windows_e_noop(monkeypatch):
    monkeypatch.setattr(instancia_unica.sys, "platform", "linux")
    assert instancia_unica.adquirir() is True
    assert instancia_unica.focar_existente() is False


class _User32Fake:
    def __init__(self, janela: int = 99, minimizada: bool = True):
        self.janela = janela
        self.minimizada = minimizada
        self.chamadas: list[tuple] = []

    def FindWindowW(self, _classe, titulo):
        self.chamadas.append(("FindWindowW", titulo))
        return self.janela

    def IsIconic(self, janela):
        return self.minimizada

    def ShowWindow(self, janela, comando):
        self.chamadas.append(("ShowWindow", janela, comando))
        return True

    def SetForegroundWindow(self, janela):
        self.chamadas.append(("SetForegroundWindow", janela))
        return True


def test_focar_existente_restaura_e_traz_para_frente():
    user32 = _User32Fake()
    assert instancia_unica.focar_existente(_user32_injetado=user32) is True
    assert ("ShowWindow", 99, 9) in user32.chamadas  # SW_RESTORE
    assert ("SetForegroundWindow", 99) in user32.chamadas


def test_focar_existente_sem_janela_principal_nao_explode():
    user32 = _User32Fake(janela=0)
    assert instancia_unica.focar_existente(_user32_injetado=user32) is False
