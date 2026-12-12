"""P0 fail-closed: banco remoto sem tenant resolvido não autentica (legado).

Sem fixture de banco: o ponto é a recusa antes de qualquer leitura de
usuário — login e primeiro-acesso devolvem o 401 genérico de sempre.
"""

from __future__ import annotations

import pytest

from app.core.config import settings
from app.services import tenants

NEON = "postgresql+psycopg://owner:dummy@ep-x.neon.tech/neondb?sslmode=require"


@pytest.fixture(autouse=True)
def _remoto_sem_tenant(monkeypatch):
    monkeypatch.setattr(settings, "database_url", NEON)
    monkeypatch.setattr(settings, "env", "local")
    monkeypatch.setattr(settings, "empresa_cnpj", "")
    monkeypatch.setattr(tenants, "_cnpj_do_cofre", lambda: "")


def test_banco_remoto_sem_tenant_e_detectado():
    assert tenants.banco_remoto_sem_tenant() is True
    with pytest.raises(RuntimeError, match="PRINTGEST_EMPRESA_CNPJ"):
        tenants.exigir_tenant_para_banco_remoto()


def test_loopback_ou_tenant_resolvido_libera(monkeypatch):
    monkeypatch.setattr(
        settings, "database_url", "postgresql+psycopg://u:p@127.0.0.1:5432/printgest"
    )
    assert tenants.banco_remoto_sem_tenant() is False

    monkeypatch.setattr(settings, "database_url", NEON)
    monkeypatch.setattr(settings, "empresa_cnpj", "32667694000101")
    assert tenants.banco_remoto_sem_tenant() is False
    tenants.exigir_tenant_para_banco_remoto()  # não levanta


def test_dev_e_test_nao_bloqueiam(monkeypatch):
    monkeypatch.setattr(settings, "env", "test")
    assert tenants.banco_remoto_sem_tenant() is False


def test_login_e_primeiro_acesso_recusam_sem_tenant():
    from fastapi import HTTPException

    from app.services import auth_service

    with pytest.raises(HTTPException) as exc:
        auth_service.login(object(), "admin", "qualquer1")
    assert exc.value.status_code == 401

    with pytest.raises(HTTPException) as exc2:
        auth_service.primeiro_acesso(object(), "admin", "nova_senha1")
    assert exc2.value.status_code == 401
