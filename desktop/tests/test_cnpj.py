"""CNPJ no desktop: regra central, máscara alfanumérica e independência de papéis.

O tipo de estabelecimento (Receita) vem do servidor em Dados da Empresa;
o papel MATRIZ/FILIAL da instalação fica em Filiais — campos distintos.
"""

import httpx
import pytest
from printgest.core import cnpj as cnpj_util
from printgest.core.api import Api
from printgest.ui.ativacao import AtivacaoWindow
from printgest.ui.modulos.configuracao import PaginaEmpresa

# ------------------------------------------------------- regra compartilhada


@pytest.mark.parametrize(
    "entrada, tipo, fonte",
    [
        ("32667694000101", "MATRIZ", "inferido"),
        ("32.667.694/0001-01", "MATRIZ", "inferido"),
        ("32667694000292", "FILIAL", "inferido"),
        ("12ABC34501DE35", "FILIAL", "inferido"),
        ("y6.7ng.m4c/0001-94", "MATRIZ", "inferido"),
    ],
)
def test_classificacao_compartilhada(entrada, tipo, fonte):
    resultado = cnpj_util.classificar(entrada)
    assert (resultado.tipo, resultado.fonte) == (tipo, fonte)


def test_cadastro_da_receita_prevalece_no_desktop():
    assert cnpj_util.classificar("Y67NGM4CMG8N93", 2).fonte == "receita"
    assert cnpj_util.classificar("Y67NGM4CMG8N93", 1).tipo == "MATRIZ"


def test_validacao_alfanumerica():
    assert cnpj_util.validar("12.ABC.345/01DE-35") is True
    assert cnpj_util.validar("32667694000102") is False


# ---------------------------------------------------------- máscara na ativação


def test_mascara_preserva_letras_cnpj_alfanumerico(app):
    api = Api(
        base_url="http://daemon.test",
        transport=httpx.MockTransport(lambda r: httpx.Response(200)),
    )
    janela = AtivacaoWindow(api, token="tok", contrato="b")
    for caractere in "12ABC34501DE35":
        janela._campo_cnpj.insert(caractere)
    assert janela._campo_cnpj.text() == "12.ABC.345/01DE-35"
    assert janela._cnpj_valido(janela._campo_cnpj.text()) is True


def test_mascara_caso_real(app):
    api = Api(
        base_url="http://daemon.test",
        transport=httpx.MockTransport(lambda r: httpx.Response(200)),
    )
    janela = AtivacaoWindow(api, token="tok", contrato="b")
    for caractere in "32667694000101":
        janela._campo_cnpj.insert(caractere)
    assert janela._campo_cnpj.text() == "32.667.694/0001-01"
    assert janela._cnpj_valido(janela._campo_cnpj.text()) is True


# ---------------------------------------------- Dados da Empresa x papel da instalação


def _api_empresa(cnpj: str, tipo: str) -> Api:
    empresa = {
        "id": 1,
        "razao_social": "Gráfica Real",
        "nome_fantasia": None,
        "cnpj": cnpj,
        "inscricao_estadual": "ISENTO",
        "ambiente_fiscal": "h",
        "cidade": "São Paulo",
        "uf": "SP",
        "ativa": True,
        "tipo_estabelecimento": tipo,
        "fonte_tipo_estabelecimento": "inferido",
    }

    def handler(request):
        if request.url.path == "/v1/config/empresa" and request.method == "GET":
            return httpx.Response(200, json={"data": empresa})
        if request.url.path.startswith("/v1/config/"):
            return httpx.Response(200, json={"data": []})
        return httpx.Response(200, json={"data": empresa})

    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(handler))
    api.autenticar({"token": "tok", "usuario": {"id": 1, "nome": "x", "login": "x"}})
    return api


def test_dados_empresa_exibe_tipo_sem_misturar_papel(app, pumpar):
    pagina = PaginaEmpresa(_api_empresa("32667694000101", "MATRIZ"))
    pumpar(lambda: pagina._razao.valor() != "")
    assert pagina._cnpj.valor() == "32667694000101"
    assert pagina._tipo_estabelecimento.valor() == "MATRIZ"
    assert pagina._fonte_tipo_estabelecimento.valor() == "inferido"
    # Campo informativo: não é editável, nem participa do payload de escrita.
    assert pagina._tipo_estabelecimento.widget.isReadOnly()
    assert "tipo_estabelecimento" not in pagina._payload()


def test_campo_cnpj_da_empresa_aceita_alfanumerico(app):
    pagina = PaginaEmpresa(_api_empresa("12ABC34501DE35", "FILIAL"))
    pagina._cnpj.widget.setText("12.ABC.345/01DE-35")
    assert pagina._cnpj.valor() == "12ABC34501DE35"
    assert pagina._validar() is None
