"""Testes unitários para o módulo de cofre (app.core.cofre).

Esses testes NÃO dependem de banco de dados PostgreSQL.
Podem ser executados isoladamente para validar a lógica de criptografia/descriptografia
do cofre de segredos locais.
"""

import os
import sys

import pytest

# Adiciona o diretório backend ao path para importar os módulos
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.cofre import (
    PREFIXO,
    disponivel,
    proteger,
    revelar,
)


class TestCofreProtege:
    """Testes para a função proteger()."""

    def test_proteger_texto_vazio_retorna_vazio(self):
        """Proteger texto vazio deve retornar string vazia."""
        assert proteger("") == ""

    def test_proteger_none_retorna_vazio(self):
        """Proteger None deve retornar string vazia."""
        assert proteger(None) == ""

    def test_proteger_texto_simples(self):
        """Proteger texto simples deve retornar string com prefixo dpapi:v1:.

        O cofre usa DPAPI, que so existe no Windows. Em Linux (CI) o
        `proteger()` devolve o texto em claro (sem cofre disponivel) — o
        teste e Windows-only, como o irmao logo abaixo.
        """
        import platform

        if platform.system() != "Windows":
            pytest.skip("Teste requer Windows com DPAPI disponível")

        resultado = proteger("minha-senha-secreta")
        assert resultado != ""
        assert resultado != "minha-senha-secreta"
        assert resultado.startswith(PREFIXO)

    def test_producao_descriptografa_corretamente_no_windows(self):
        """No Windows com DPAPI disponível, proteger e revelar deve ser simétrico."""
        import platform

        if platform.system() != "Windows":
            pytest.skip("Teste requer Windows com DPAPI disponível")

        texto_original = "minha-senha-super-secreta-12345"
        cifrado = proteger(texto_original)
        revelado = revelar(cifrado)
        assert revelado == texto_original


class TestRevelar:
    """Testes para a função revelar()."""

    def test_revelar_texto_vazio_retorna_vazio(self):
        """Revelar texto vazio deve retornar string vazia."""
        assert revelar("") == ""

    def test_revelar_none_retorna_vazio(self):
        """Revelar None deve retornar string vazia."""
        assert revelar(None) == ""

    def test_revelar_texto_sem_prefixo_retorna_mesmo_texto(self):
        """Texto sem o prefixo dpapi:v1: deve ser devolvido como está."""
        texto = "texto-em-texto-puro"
        assert revelar(texto) == texto

    def test_revelar_protegido_em_windows_sem_cofre_retorna_vazio(self):
        """Em ambiente sem DPAPI (Linux), revelar texto cifrado deve retornar vazio."""
        # Em sistemas sem Windows, _cript32() retorna None, então revelar de
        # texto cifrado deve retornar string vazia.
        cifrado = PREFIXO + "dGVzdA=="  # "teste" em base64
        resultado = revelar(cifrado)
        assert resultado == ""


class TestVariacaoRevelar:
    """Testes para variações da função revelar."""

    def test_revelar_valor_puro_retorna_mesmo_valor(self):
        """Valor puro (não cifrado) deve retornar o mesmo valor."""
        assert revelar("senha-em-texto-puro") == "senha-em-texto-puro"

    def test_revelar_vazio_retorna_vazio(self):
        """Revelar string vazia deve retornar string vazia."""
        assert revelar("") == ""


class TestCofreDisponivel:
    """Testes para a função disponivel()."""

    def test_disponivel_retorna_booleano(self):
        """disponível() deve retornar booleano."""
        resultado = disponivel()
        assert isinstance(resultado, bool)


class TestCifraDescriptografia:
    """Testes de criptografia e descriptografia round-trip."""

    def test_proteger_e_revelar_round_trip_windows(self):
        """Em Windows com DPAPI disponível, proteger e revelar deve ser simétrico."""
        import platform

        if platform.system() != "Windows":
            pytest.skip("Teste requer Windows com DPAPI disponível")

        texto_original = "minha-senha-super-secreta-12345"
        cifrado = proteger(texto_original)
        revelado = revelar(cifrado)
        assert revelado == texto_original
