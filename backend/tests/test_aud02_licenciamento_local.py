"""AUD-02 (#2) — licenciamento não confia cegamente no estado local.

- Flag `PRINTGEST_LICENCA_DESABILITADA` só vale em dev/test explícito.
- Sem `expira_em`, teto de confiança local a partir da última validação.
- Cofre recusa texto puro fora de dev/test (gravar e ler).
- Guarda de relógio RF-RN-07 (`ultimo_instante_visto`).
- Assinatura RS256 do token do Contrato B verificada com a chave pública.
"""

import base64
import datetime as dt
import json
import logging

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi import HTTPException

from app.core import cofre
from app.core.config import Settings, settings
from app.models.licenca import Licenca
from app.services import licensa_contrato_b as contrato_b
from app.services import licensa_service


@pytest.fixture(autouse=True)
def _relogio_limpo(monkeypatch):
    monkeypatch.setattr(licensa_service, "_ULTIMO_INSTANTE_VISTO", None)
    licensa_service._abrir_chave.cache_clear()
    yield
    licensa_service._abrir_chave.cache_clear()


def _licenca(**campos) -> Licenca:
    """Linha local solta (sem banco) com chave legível no ambiente de teste."""
    lic = Licenca(
        chave_ativacao="A1B2-C3D4-E5F6-7890",
        status=licensa_service.STATUS_ATIVA,
        entitlements={},
    )
    for chave, valor in campos.items():
        setattr(lic, chave, valor)
    return lic


# --------------------------------------------------------------------- flag
@pytest.mark.parametrize("env", ["producao", "local", "qualquer-outro", ""])
def test_flag_ignorada_fora_de_dev_test(env):
    cfg = Settings(_env_file=None, env=env, licenca_desabilitada=True)
    assert cfg.licenca_desabilitada_efetiva is False


@pytest.mark.parametrize("env", ["dev", "test", " DEV "])
def test_flag_vale_em_dev_test_explicito(env):
    cfg = Settings(_env_file=None, env=env, licenca_desabilitada=True)
    assert cfg.licenca_desabilitada_efetiva is True


def test_flag_em_producao_loga_erro_na_subida(caplog):
    cfg = Settings(
        _env_file=None,
        env="producao",
        licenca_desabilitada=True,
        admin_inicial_primeiro_acesso=True,
        database_url="postgresql+psycopg://u:p@127.0.0.1:5432/db",
    )
    with caplog.at_level(logging.ERROR, logger="app.core.config"):
        cfg.validar_producao()  # não recusa subir, mas ignora a flag
    assert "LICENCA_DESABILITADA" in caplog.text
    assert cfg.licenca_desabilitada_efetiva is False


def test_servico_ignora_flag_em_producao(monkeypatch):
    monkeypatch.setattr(settings, "licenca_desabilitada", True)
    monkeypatch.setattr(settings, "env", "producao")
    assert licensa_service._desabilitada() is False
    monkeypatch.setattr(settings, "env", "dev")
    assert licensa_service._desabilitada() is True


# ------------------------------------------------------- teto sem expira_em
def test_sem_expira_em_ativa_dentro_do_teto_local():
    lic = _licenca(
        expira_em=None,
        ultima_validacao=licensa_service._agora() - dt.timedelta(days=10),
    )
    assert licensa_service._estado(lic) == licensa_service.ESTADO_ATIVA


def test_sem_expira_em_tolerancia_apos_teto_e_leitura_depois():
    agora = licensa_service._agora()
    em_tolerancia = _licenca(
        expira_em=None, ultima_validacao=agora - dt.timedelta(days=91)
    )
    assert licensa_service._estado(em_tolerancia) == licensa_service.ESTADO_TOLERANCIA

    vencida = _licenca(expira_em=None, ultima_validacao=agora - dt.timedelta(days=100))
    assert licensa_service._estado(vencida) == licensa_service.ESTADO_LEITURA


def test_sem_expira_em_e_sem_validacao_nao_e_ativa():
    """Linha plantada sem validação online não ganha vigência eterna."""
    lic = _licenca(expira_em=None, ultima_validacao=None)
    assert licensa_service._estado(lic) == licensa_service.ESTADO_LEITURA


def test_sem_expira_em_respeita_grace_gravado():
    """Contrato B sem vigência: o grace gravado limita mesmo com teto maior."""
    agora = licensa_service._agora()
    lic = _licenca(
        expira_em=None,
        ultima_validacao=agora,
        tolerancia_expira_em=agora - dt.timedelta(hours=1),
    )
    assert licensa_service._estado(lic) == licensa_service.ESTADO_LEITURA


# -------------------------------------------------------------------- cofre
def test_cofre_recusa_texto_puro_em_producao(monkeypatch):
    monkeypatch.setattr(settings, "env", "producao")
    monkeypatch.setattr(settings, "cofre", "nenhum")
    with pytest.raises(cofre.CofreIndisponivel):
        cofre.proteger("segredo-de-teste")
    # Valor plantado/legado sem prefixo não é credencial válida.
    assert cofre.revelar("segredo-em-texto-puro") == ""


def test_cofre_sem_dpapi_recusa_em_producao(monkeypatch):
    monkeypatch.setattr(settings, "env", "local")
    monkeypatch.setattr(settings, "cofre", "dpapi")
    if cofre.disponivel():  # Windows com DPAPI: cifra de verdade
        guardado = cofre.proteger("segredo-de-teste")
        assert guardado.startswith(cofre.PREFIXO)
        assert cofre.revelar(guardado) == "segredo-de-teste"
    else:
        with pytest.raises(cofre.CofreIndisponivel):
            cofre.proteger("segredo-de-teste")


def test_cofre_texto_puro_aceito_em_test(monkeypatch):
    monkeypatch.setattr(settings, "env", "test")
    monkeypatch.setattr(settings, "cofre", "nenhum")
    assert cofre.proteger("segredo-de-teste") == "segredo-de-teste"
    assert cofre.revelar("segredo-de-teste") == "segredo-de-teste"


# ------------------------------------------------------------ guarda relógio
def test_retrocesso_de_relogio_nao_prolonga_licenca():
    """Relógio voltado 2 h: estado calculado pelo último instante visto."""
    agora = licensa_service._agora()
    lic = _licenca(
        expira_em=agora + dt.timedelta(hours=1),
        ultima_validacao=agora,
        entitlements={
            "ultimo_instante_visto": (agora + dt.timedelta(hours=2)).isoformat()
        },
    )
    # Pelo relógio atual estaria ativa; pelo último instante visto, venceu.
    assert licensa_service._estado(lic) == licensa_service.ESTADO_TOLERANCIA


def test_retrocesso_pequeno_e_ajuste_de_ntp():
    agora = licensa_service._agora()
    lic = _licenca(
        expira_em=agora + dt.timedelta(minutes=2),
        ultima_validacao=agora,
        entitlements={
            "ultimo_instante_visto": (agora + dt.timedelta(minutes=5)).isoformat()
        },
    )
    assert licensa_service._estado(lic) == licensa_service.ESTADO_ATIVA


# ------------------------------------------------------------------- RS256
def _par_de_chaves():
    privada = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem_publica = (
        privada.public_key()
        .public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("ascii")
    )
    return privada, pem_publica


def _b64url(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).rstrip(b"=").decode("ascii")


def _token(privada, claims: dict, alg: str = "RS256") -> str:
    cabecalho = _b64url(json.dumps({"alg": alg, "typ": "JWT"}).encode())
    payload = _b64url(json.dumps(claims).encode())
    assinatura = privada.sign(
        f"{cabecalho}.{payload}".encode("ascii"),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    return f"{cabecalho}.{payload}.{_b64url(assinatura)}"


def _claims(**overrides) -> dict:
    agora = licensa_service._agora()
    claims = {
        "sub": "licenca-teste",
        "exp": int((agora + dt.timedelta(minutes=15)).timestamp()),
    }
    claims.update(overrides)
    return claims


def test_assinatura_rs256_valida():
    privada, pem_publica = _par_de_chaves()
    token = _token(privada, _claims())
    claims = contrato_b._verificar_assinatura_token(token, pem_publica)
    assert claims["sub"] == "licenca-teste"


def test_assinatura_rs256_invalida_recusada():
    privada, pem_publica = _par_de_chaves()
    outra_privada, _ = _par_de_chaves()
    # Assinado com outra chave: não confere com a pública conhecida.
    token = _token(outra_privada, _claims())
    with pytest.raises(ValueError, match="assinatura"):
        contrato_b._verificar_assinatura_token(token, pem_publica)
    # Payload adulterado depois de assinar.
    cabecalho, _payload, assinatura = _token(privada, _claims()).split(".")
    adulterado = (
        f"{cabecalho}.{_b64url(json.dumps(_claims(sub='outra')).encode())}.{assinatura}"
    )
    with pytest.raises(ValueError, match="assinatura"):
        contrato_b._verificar_assinatura_token(adulterado, pem_publica)


def test_token_sem_rs256_ou_expirado_recusado():
    privada, pem_publica = _par_de_chaves()
    with pytest.raises(ValueError, match="RS256"):
        contrato_b._verificar_assinatura_token(
            _token(privada, _claims(), alg="none"), pem_publica
        )
    expirado = _claims(
        exp=int((licensa_service._agora() - dt.timedelta(hours=1)).timestamp())
    )
    with pytest.raises(ValueError, match="expirado"):
        contrato_b._verificar_assinatura_token(_token(privada, expirado), pem_publica)


def test_token_invalido_nao_ativa_nem_renova():
    """Portão do _persistir: 502 e nada persistido (estado anterior mantido)."""
    _privada, pem_publica = _par_de_chaves()
    outra_privada, _ = _par_de_chaves()
    dados = {
        "token": _token(outra_privada, _claims()),
        "chave_publica_pem": pem_publica,
    }
    with pytest.raises(HTTPException) as exc:
        contrato_b._exigir_token_valido(dados, None)
    assert exc.value.status_code == 502


def test_token_valido_com_chave_guardada_passa():
    privada, pem_publica = _par_de_chaves()
    lic = _licenca(entitlements={"chave_publica_pem": pem_publica})
    # Resposta sem chave pública: usa a guardada de resposta anterior.
    contrato_b._exigir_token_valido({"token": _token(privada, _claims())}, lic)


def test_token_sem_chave_publica_conhecida_aceito_com_log(caplog):
    """Compatibilidade até o RedGest enviar a chave: aceita, mas registra."""
    privada, _pem = _par_de_chaves()
    with caplog.at_level(logging.ERROR, logger="app.services.licensa_contrato_b"):
        contrato_b._exigir_token_valido({"token": _token(privada, _claims())}, None)
    assert "NÃO verificada" in caplog.text
