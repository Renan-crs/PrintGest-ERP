"""Serviço de inquilino (`app/services/tenants.py`).

O serviço decide **qual filial** a operação do daemon usa — é a base do
isolamento multi-tenant. Os testes aqui cobrem os caminhos que quebram em
produção sem dar erro visível (o mais grave deles: `NameError` no aviso de
fallback global, que só acontecia com mais de uma empresa no banco).
"""

from __future__ import annotations

import uuid

import pytest

from app.db import SessionLocal
from app.models.core import Empresa, Filial
from app.services import tenants


@pytest.fixture
def db(_banco_teste, client):
    """Sessão no banco de teste, já com o bootstrap (empresa + filial).

    Depende de `client` porque o bootstrap (empresa + filial matriz) roda no
    lifespan da aplicação — sem ele o banco está vazio e não há o que testar.
    """
    SessionLocal.configure(bind=_banco_teste, expire_on_commit=False)
    sessao = SessionLocal()
    try:
        yield sessao
    finally:
        sessao.close()


@pytest.fixture
def criar_empresa(db):
    """Cria uma empresa extra (cenário multi-tenant) e remove no final.

    A suíte divide o mesmo banco entre testes: sem a limpeza, a segunda
    empresa de um teste contaminaria o "caminho de uma empresa só" de outro.

    O CNPJ é gerado (não fixo): outros testes da suíte usam CNPJs
    hard-coded (o de licenciamento, por exemplo) e um valor fixo aqui
    colidiria com o `unique` de `empresa.cnpj`.
    """
    criadas: list[Empresa] = []

    def _criar(cnpj: str | None = None) -> Empresa:
        if cnpj is None:
            cnpj = f"9{uuid.uuid4().hex[:13]}"
        empresa = Empresa(razao_social="Gráfica de Teste", cnpj=cnpj)
        db.add(empresa)
        db.flush()
        filial = Filial(
            empresa_id=empresa.id,
            nome="Filial Teste",
            cnpj=cnpj,
            papel="MATRIZ",
            ativa=True,
        )
        db.add(filial)
        db.commit()
        criadas.append(empresa)
        return empresa

    yield _criar

    for empresa in criadas:
        db.query(Filial).filter(Filial.empresa_id == empresa.id).delete()
        db.query(Empresa).filter(Empresa.id == empresa.id).delete()
    db.commit()


# ------------------------------------------------- fallback de filial global


def test_primeira_filial_em_banco_com_uma_empresa(db):
    """Caminho normal (dev/demo): devolve a primeira filial do banco."""
    filial = tenants.primeira_filial(db)
    assert filial is not None
    # Tem que ser o INTEIRO do id — e nao a `Row` do SQLAlchemy.
    # Regressao: `.first()` numa query de uma coluna devolve `(1,)`; esse
    # valor ia parar como `filial_id` de gravacao e estourar no bind do
    # parametro. O teste antigo comparava Row com Row (tautologia) e nao
    # pegava nada.
    assert isinstance(filial, int)
    assert filial == db.query(Filial.id).order_by(Filial.id).limit(1).scalar()


def test_filial_efetiva_e_de_gravacao_devolvem_inteiro_no_legado(db):
    """O fallback single-tenant (sem CNPJ de inquilino) alimenta `filial_id`
    de leitura+escrita: o valor precisa ser utilizavel como parametro."""
    filial = tenants.primeira_filial(db)
    assert isinstance(filial, int)

    # `filial_efetiva`/`filial_de_gravacao` so caem no legado quando NAO ha
    # inquilino configurado — e o banco de teste nao tem CNPJ de inquilino.
    efetiva = tenants.filial_efetiva(db, None)
    assert isinstance(efetiva, int)
    assert efetiva == filial

    gravacao = tenants.filial_de_gravacao(db, None)
    assert isinstance(gravacao, int)
    assert gravacao == filial

    # O valor tem que servir como parametro de bind (o uso real).
    consulta = db.query(Filial.id).filter(Filial.id.in_([efetiva])).all()
    assert consulta == [(filial,)]


def test_primeira_filial_nao_quebra_com_mais_de_uma_empresa(db, criar_empresa):
    """Banco multi-empresa: a função **não pode levantar NameError**.

    Regressão: o aviso usava `global _FALLBACK_AVISADO` sem a variável
    existir no módulo. Em qualquer banco com mais de uma empresa (exatamente
    o Neon compartilhado) a leitura levantava `NameError` e derrubava a
    função — que é o fallback usado quando o inquilino não está configurado.

    Este teste não toca em nenhum interno: chama a função como a aplicação
    chamaria. Se a definição sumir de novo, ele quebra aqui.
    """
    criar_empresa()
    filial = tenants.primeira_filial(db)
    assert filial is not None


def test_aviso_de_fallback_e_emitido_na_primeira_chamada(
    db, criar_empresa, caplog, monkeypatch
):
    """O fallback global avisa no log que está operando sem escopo."""
    criar_empresa()
    monkeypatch.setattr(tenants, "_FALLBACK_AVISADO", False)

    with caplog.at_level("WARNING"):
        tenants.primeira_filial(db)

    assert any("Fallback de filial GLOBAL" in r.message for r in caplog.records)


def test_aviso_de_fallback_sai_so_uma_vez(db, criar_empresa, caplog, monkeypatch):
    """O aviso é informational — não pode inundar o log a cada chamada."""
    criar_empresa()
    monkeypatch.setattr(tenants, "_FALLBACK_AVISADO", False)

    with caplog.at_level("WARNING"):
        tenants.primeira_filial(db)
        tenants.primeira_filial(db)
        tenants.primeira_filial(db)

    avisos = [r for r in caplog.records if "Fallback de filial GLOBAL" in r.message]
    assert len(avisos) == 1


def test_fallback_levanta_a_flag_de_aviso(db, criar_empresa, monkeypatch):
    """Depois de avisar, a flag fica ligada — o aviso não se repete."""
    criar_empresa()
    monkeypatch.setattr(tenants, "_FALLBACK_AVISADO", False)

    tenants.primeira_filial(db)
    assert tenants._FALLBACK_AVISADO is True


# ------------------------------------------------------ matriz do inquilino


def test_matriz_do_inquilino_usa_o_cnpj_configurado(db, criar_empresa, monkeypatch):
    """Com CNPJ do inquilino, a matriz é a DAQUELE inquilino — nunca a
    primeira filial do banco (que pode ser de outra empresa)."""
    empresa = criar_empresa()
    matriz = (
        db.query(Filial)
        .filter(Filial.empresa_id == empresa.id, Filial.papel == "MATRIZ")
        .one()
    )

    monkeypatch.setattr(tenants, "cnpj_do_tenant", lambda: empresa.cnpj)
    assert tenants.filial_matriz_do_tenant(db) == matriz.id


def test_matriz_ignora_filial_de_outra_empresa(db, criar_empresa, monkeypatch):
    """A matriz do inquilino NÃO pode ser a filial de outra empresa."""
    empresa = criar_empresa()
    monkeypatch.setattr(tenants, "cnpj_do_tenant", lambda: empresa.cnpj)

    matriz = tenants.filial_matriz_do_tenant(db)
    assert matriz is not None
    filial = db.query(Filial).filter(Filial.id == matriz).one()
    assert filial.empresa_id == empresa.id


# ---------------------------------------------------------- inquilino vazio


def test_inquilino_sem_matriz_cai_na_primeira_filial_do_inquilino(
    db, criar_empresa, monkeypatch
):
    """Inquilino configurado SEM matriz: cai na PRIMEIRA filial **do
    inquilino** — nunca na de outra empresa."""
    empresa = criar_empresa()
    monkeypatch.setattr(tenants, "cnpj_do_tenant", lambda: empresa.cnpj)
    # A filial extra tem papel MATRIZ; remove para simular o caso sem matriz.
    db.query(Filial).filter(Filial.empresa_id == empresa.id).update({"papel": None})
    db.commit()

    matriz = tenants.filial_matriz_do_tenant(db)
    assert matriz is not None
    filial = db.query(Filial).filter(Filial.id == matriz).one()
    assert filial.empresa_id == empresa.id


def test_sem_inquilino_configurado_nao_ha_matriz(db, monkeypatch):
    """Single-tenant legado (sem CNPJ): `None` — não há matriz de inquilino."""
    monkeypatch.setattr(tenants, "cnpj_do_tenant", lambda: "")
    assert tenants.filial_matriz_do_tenant(db) is None
    assert tenants.inquilino_configurado() is False
