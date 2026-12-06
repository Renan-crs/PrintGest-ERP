"""Testes do utilitário central de CNPJ (Receita Federal) e sua integração.

Cobre CNPJ numérico e alfanumérico, normalização, DVs módulo 11, classificação
MATRIZ/FILIAL com fonte, e — sobretudo — a INDEPENDÊNCIA entre o tipo de
estabelecimento (Receita) e o papel da instalação (PrintGest/RedGest).
"""

import pytest

from app.core import cnpj as cnpj_util

# --------------------------------------------------------------- normalizar


class TestNormalizar:
    @pytest.mark.parametrize(
        "entrada, esperado",
        [
            ("32667694000101", "32667694000101"),
            ("32.667.694/0001-01", "32667694000101"),
            ("y6.7ng.m4c/0001-94", "Y67NGM4C000194"),
            ("12.ABC.345/01DE-35", "12ABC34501DE35"),
            ("  32667694000101  ", "32667694000101"),
            (32667694000101, "32667694000101"),
        ],
    )
    def test_normaliza_sem_perder_letras(self, entrada, esperado):
        assert cnpj_util.normalizar(entrada) == esperado

    def test_recupera_zeros_perdidos_por_numero(self):
        # 623904000173 (12 dígitos) veio de campo numérico: faltam 2 zeros.
        assert cnpj_util.normalizar(623904000173) == "00623904000173"

    def test_sem_valor(self):
        assert cnpj_util.normalizar(None) == ""


# ----------------------------------------------------------------- validar


class TestValidar:
    @pytest.mark.parametrize(
        "cnpj",
        [
            "32667694000101",
            "32667694000292",
            "32667694000373",
            "11222333000181",
            "12345678000195",
            "12ABC34501DE35",
            "Y67NGM4C000194",
            "Y67NGM4CMG8N93",
            "y6.7ng.m4c/0001-94",
            "623904000173",
            "32.667.694/0001-01",
        ],
    )
    def test_casos_validos(self, cnpj):
        assert cnpj_util.validar(cnpj) is True

    def test_dv_errado(self):
        assert cnpj_util.validar("32667694000102") is False

    def test_sem_formato(self):
        assert cnpj_util.validar("123") is False
        assert cnpj_util.validar("12ABC34501DE3") is False


# ------------------------------------------------------------------ partes


class TestPartes:
    def test_caso_real(self):
        partes = cnpj_util.partes("32.667.694/0001-01")
        assert partes.raiz == "32667694"
        assert partes.ordem == "0001"
        assert partes.dv == "01"

    def test_alfanumerico(self):
        partes = cnpj_util.partes("12.ABC.345/01DE-35")
        assert partes.raiz == "12ABC345"
        assert partes.ordem == "01DE"
        assert partes.dv == "35"


# -------------------------------------------------------------- classificar


class TestClassificar:
    @pytest.mark.parametrize(
        "cnpj, tipo",
        [
            ("32667694000101", "MATRIZ"),
            ("32667694000292", "FILIAL"),
            ("32667694000373", "FILIAL"),
            ("11222333000181", "MATRIZ"),
            ("12345678000195", "MATRIZ"),
            ("12ABC34501DE35", "FILIAL"),  # ordem 01DE
            ("Y67NGM4C000194", "MATRIZ"),  # ordem 0001, raiz alfanumérica
            ("Y67NGM4CMG8N93", "FILIAL"),  # ordem MG8N
            ("y6.7ng.m4c/0001-94", "MATRIZ"),  # minúsculas + máscara
        ],
    )
    def test_heuristica_da_ordem(self, cnpj, tipo):
        resultado = cnpj_util.classificar(cnpj)
        assert resultado.tipo == tipo
        assert resultado.fonte == "inferido"

    @pytest.mark.parametrize(
        "dado_cadastral, tipo",
        [
            (1, "MATRIZ"),
            ("1", "MATRIZ"),
            ("MATRIZ", "MATRIZ"),
            (2, "FILIAL"),
            ("2", "FILIAL"),
            ("FILIAL", "FILIAL"),
        ],
    )
    def test_dado_cadastral_da_receita_prevalece(self, dado_cadastral, tipo):
        resultado = cnpj_util.classificar("Y67NGM4CMG8N93", dado_cadastral)
        assert resultado.tipo == tipo
        assert resultado.fonte == "receita"

    def test_cadastro_pode_elevar_filial_a_matriz(self):
        # No modelo alfanumérico a matriz pode ter ordem diferente de 0001.
        assert cnpj_util.classificar("Y67NGM4CMG8N93", 1).tipo == "MATRIZ"

    def test_sem_dado_cadastral_nao_afirma_receita(self):
        assert cnpj_util.classificar("32667694000101").fonte == "inferido"


# ------------------------------------------------------------ mesma empresa


class TestMesmaEmpresa:
    def test_mesma_raiz(self):
        assert cnpj_util.mesma_empresa("32667694000101", "32667694000292") is True
        assert cnpj_util.mesma_empresa("32667694000101", "32667694000373") is True

    def test_raizes_diferentes(self):
        assert cnpj_util.mesma_empresa("32667694000101", "11222333000181") is False
        assert cnpj_util.mesma_empresa("32667694000101", "32667695000101") is False

    def test_compara_so_raiz_alfanumerica(self):
        assert cnpj_util.mesma_empresa("Y67NGM4C000194", "Y67NGM4CMG8N93") is True

    def test_mascara_e_caixa(self):
        assert cnpj_util.mesma_empresa("32.667.694/0001-01", "32667694000292") is True


# ------------------------------------------------------------ caso real + UI


@pytest.fixture()
def _restaurar_cnpj_e_papel(client):
    """Restaura CNPJ/papel alterados pelos testes abaixo.

    O bootstrap usa o CNPJ da empresa demo como fallback do inquilino: se o
    teste deixa o CNPJ trocado, o bootstrap da suíte seguinte cria uma SEGUNDA
    empresa demo (com outro admin) e a escolha de admin por `.first()` sem
    ordem passa a ser aleatória — o dashboard lia a filial errada.
    """
    from app.db import SessionLocal
    from app.models.core import Empresa, Filial

    sessao = SessionLocal()
    try:
        cnpjs = {e.id: e.cnpj for e in sessao.query(Empresa).all()}
        papeis = {f.id: f.papel for f in sessao.query(Filial).all()}
    finally:
        sessao.close()

    yield

    sessao = SessionLocal()
    try:
        for empresa in sessao.query(Empresa).all():
            if empresa.id in cnpjs and empresa.cnpj != cnpjs[empresa.id]:
                empresa.cnpj = cnpjs[empresa.id]
        for filial in sessao.query(Filial).all():
            if filial.id in papeis and filial.papel != papeis[filial.id]:
                filial.papel = papeis[filial.id]
        sessao.commit()
    finally:
        sessao.close()


@pytest.mark.usefixtures("_restaurar_cnpj_e_papel")
class TestCasoRealNaAPI:
    """O CNPJ 32667694000101 é MATRIZ em toda a aplicação — e o papel é outro eixo."""

    def test_empresa_e_filial_exibem_matriz_sem_misturar_papel(
        self, client, admin_token
    ):
        headers = {"Authorization": f"Bearer {admin_token}"}
        resp = client.put(
            "/v1/config/empresa",
            headers=headers,
            json={"cnpj": "32.667.694/0001-01"},
        )
        assert resp.status_code == 200, resp.text
        empresa = client.get("/v1/config/empresa", headers=headers).json()["data"]
        assert empresa["cnpj"] == "32667694000101"
        assert empresa["tipo_estabelecimento"] == "MATRIZ"
        assert empresa["fonte_tipo_estabelecimento"] == "inferido"

        # Papel da instalação é editável e NÃO altera o tipo Receita.
        filial = client.get("/v1/plataforma/filiais", headers=headers).json()["data"][0]
        assert filial["tipo_estabelecimento"] == "MATRIZ"
        resp = client.put(
            f"/v1/plataforma/filiais/{filial['id']}",
            headers=headers,
            json={"papel": "FILIAL"},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"]["papel"] == "FILIAL"
        assert resp.json()["data"]["tipo_estabelecimento"] == "MATRIZ"
        assert resp.json()["data"]["fonte_tipo_estabelecimento"] == "inferido"

    def test_dado_cadastral_configurado_muda_a_fonte(
        self, client, admin_token, monkeypatch
    ):
        from app.core import config as config_mod

        monkeypatch.setattr(
            config_mod.settings, "empresa_identificador_estabelecimento", "1"
        )
        headers = {"Authorization": f"Bearer {admin_token}"}
        resp = client.put(
            "/v1/config/empresa",
            headers=headers,
            json={"cnpj": "Y67NGM4CMG8N93"},
        )
        assert resp.status_code == 200, resp.text
        empresa = client.get("/v1/config/empresa", headers=headers).json()["data"]
        assert empresa["tipo_estabelecimento"] == "MATRIZ"
        assert empresa["fonte_tipo_estabelecimento"] == "receita"
