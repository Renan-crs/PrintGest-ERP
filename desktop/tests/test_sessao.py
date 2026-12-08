"""Sessão persistente (regra de produto): login se repete só ao reiniciar o
computador ou no Sair — nunca por tempo fechado nem por reabrir o programa.

R10: a cópia local passa a ser cifrada; os testes usam um "DPAPI falso"
reversível para serem executáveis em Linux/CI.
"""

from __future__ import annotations

import base64
import json

import pytest
from printgest.core import cofre_local, sessao

_USUARIO = {"id": 1, "nome": "Ana", "login": "ana", "nivel_acesso": "admin"}


@pytest.fixture()
def arquivo_sessao(tmp_path, monkeypatch):
    """Isola o arquivo de sessão por teste (nunca tocar no `~` real)."""
    alvo = tmp_path / ".printgest" / "session.json"
    monkeypatch.setattr(sessao, "SESSION_FILE", alvo)
    monkeypatch.setattr(cofre_local, "proteger", lambda dados: dados)
    monkeypatch.setattr(cofre_local, "desproteger", lambda blob: blob)
    monkeypatch.setattr(cofre_local, "protegido_pelo_sistema", lambda: False)
    return alvo


def _payload(arquivo) -> dict:
    """Lê o payload, seja do formato cifrado (v2) ou do legado."""
    registro = json.loads(arquivo.read_text(encoding="utf-8"))
    if registro.get("versao") == 2:
        return json.loads(base64.b64decode(registro["dados"]))
    return registro


def _sobrescrever(arquivo, dados: dict) -> None:
    """Altera o payload preservando o formato do arquivo."""
    registro = json.loads(arquivo.read_text(encoding="utf-8"))
    if registro.get("versao") == 2:
        registro["dados"] = base64.b64encode(
            json.dumps(dados).encode("utf-8")
        ).decode("ascii")
    else:
        registro = dados
    arquivo.write_text(json.dumps(registro), encoding="utf-8")


def test_salvar_e_carregar_mesmo_boot(arquivo_sessao, monkeypatch):
    monkeypatch.setattr(sessao, "tempo_boot", lambda: 1000.0)
    sessao.salvar_sessao("tok-123", _USUARIO)

    dados = sessao.carregar_sessao()

    assert dados is not None
    assert dados["token"] == "tok-123"
    assert dados["usuario"] == _USUARIO


def test_sem_expiracao_por_tempo(arquivo_sessao, monkeypatch):
    """A cópia local NÃO expira: sem timeout de 8 h (validade é do servidor)."""
    monkeypatch.setattr(sessao, "tempo_boot", lambda: 1000.0)
    sessao.salvar_sessao("tok-123", _USUARIO)

    dados = _payload(arquivo_sessao)
    dados["antiguidade_horas"] = 999
    _sobrescrever(arquivo_sessao, dados)

    assert sessao.carregar_sessao() is not None


def test_reinicio_do_computador_pede_login(arquivo_sessao, monkeypatch):
    """Boot time mudou → o computador reiniciou → sessão não vale mais."""
    monkeypatch.setattr(sessao, "tempo_boot", lambda: 1000.0)
    sessao.salvar_sessao("tok-123", _USUARIO)

    monkeypatch.setattr(sessao, "tempo_boot", lambda: 700000.0)

    assert sessao.carregar_sessao() is None
    assert not arquivo_sessao.exists()


def test_hash_divergente_limpa_sessao(arquivo_sessao, monkeypatch):
    monkeypatch.setattr(sessao, "tempo_boot", lambda: 1000.0)
    sessao.salvar_sessao("tok-123", _USUARIO)

    dados = _payload(arquivo_sessao)
    dados["usuario"]["nome"] = "Editado"
    _sobrescrever(arquivo_sessao, dados)

    assert sessao.carregar_sessao() is None


def test_boot_indisponivel_e_tolerante(arquivo_sessao, monkeypatch):
    """Sem como detectar o boot (`None`), a sessão é mantida (tolerante)."""
    monkeypatch.setattr(sessao, "tempo_boot", lambda: None)
    sessao.salvar_sessao("tok-123", _USUARIO)

    monkeypatch.setattr(sessao, "tempo_boot", lambda: None)
    assert sessao.carregar_sessao() is not None


def test_limpar_sessao(arquivo_sessao, monkeypatch):
    monkeypatch.setattr(sessao, "tempo_boot", lambda: 1000.0)
    sessao.salvar_sessao("tok-123", _USUARIO)
    sessao.limpar_sessao()

    assert sessao.carregar_sessao() is None


# ------------------------------------------------------------------- R10


def test_token_nao_e_gravado_em_claro(arquivo_sessao, monkeypatch):
    """O payload só é gravado depois de passar pelo cofre (DPAPI no Windows)."""
    monkeypatch.setattr(sessao, "tempo_boot", lambda: 1000.0)
    monkeypatch.setattr(
        cofre_local,
        "proteger",
        lambda dados: b"cifrado:" + base64.b64encode(dados),
    )
    monkeypatch.setattr(
        cofre_local,
        "desproteger",
        lambda blob: base64.b64decode(blob.split(b":", 1)[1]),
    )

    sessao.salvar_sessao("tok-segredo-123", _USUARIO)

    bruto = arquivo_sessao.read_text(encoding="utf-8")
    assert "tok-segredo-123" not in bruto
    assert json.loads(bruto)["versao"] == 2
    assert sessao.carregar_sessao()["token"] == "tok-segredo-123"


def test_migra_arquivo_legado_para_formato_cifrado(arquivo_sessao, monkeypatch):
    """Sessão gravada antes da correção continua válida e é migrada ao ler."""
    monkeypatch.setattr(sessao, "tempo_boot", lambda: 1000.0)
    legado = {
        "token": "tok-legado",
        "usuario": _USUARIO,
        "boot": 1000.0,
        "hash": sessao._hash_sessao("tok-legado", _USUARIO),
    }
    arquivo_sessao.parent.mkdir(parents=True, exist_ok=True)
    arquivo_sessao.write_text(json.dumps(legado), encoding="utf-8")

    assert sessao.carregar_sessao()["token"] == "tok-legado"
    assert json.loads(arquivo_sessao.read_text(encoding="utf-8"))["versao"] == 2


def test_blob_cifrado_no_windows_nao_e_lido_em_outro_sistema(
    arquivo_sessao, monkeypatch
):
    """Um blob DPAPI não é reinterpretado como texto fora do Windows."""
    monkeypatch.setattr(sessao, "tempo_boot", lambda: 1000.0)
    sessao.salvar_sessao("tok-123", _USUARIO)
    registro = json.loads(arquivo_sessao.read_text(encoding="utf-8"))
    registro["protegido"] = True
    arquivo_sessao.write_text(json.dumps(registro), encoding="utf-8")

    assert sessao.carregar_sessao() is None
