"""Testes unitários para app.core.security - funções de hash de senha e tokens de sessão.

Estes testes NÃO dependem de banco de dados PostgreSQL.
Podem ser executados isoladamente para validar a lógica de segurança.
"""

import pytest

from app.core.security import (
    hash_password,
    verify_password,
    gerar_token_sessao,
    hash_token,
)


class TestHashPassword:
    """Testes para hash_password()."""

    def test_hash_password_retorna_string_nao_vazia(self):
        """hash_password deve retornar uma string não vazia."""
        resultado = hash_password("senha123")
        assert isinstance(resultado, str)
        assert len(resultado) > 0

    def test_hash_password_formato_pbkdf2(self):
        """hash_password deve retornar string no formato pbkdf2_sha256."""
        resultado = hash_password("senha123")
        partes = resultado.split("$")
        assert partes[0] == "pbkdf2_sha256"
        assert len(partes) == 4  # algoritmo, iteracoes, salt, digest

    def test_hash_password_senha_diferente_hash_diferente(self):
        """Senhas diferentes devem gerar hashes diferentes (salto aleatório)."""
        h1 = hash_password("senha123")
        h2 = hash_password("senha123")
        assert h1 != h2  # salt aleatório garante hashes diferentes

    def test_hash_password_senha_vazia(self):
        """Senha vazia deve gerar hash válido (não deve falhar)."""
        resultado = hash_password("")
        assert isinstance(resultado, str)
        assert len(resultado) > 0


class TestVerifyPassword:
    """Testes para verify_password()."""

    def test_verify_password_senha_correta(self):
        """Senha correta deve retornar True."""
        senha = "minha-senha-secreta-123"
        h = hash_password(senha)
        assert verify_password(senha, h) is True

    def test_verify_password_senha_errada(self):
        """Senha errada deve retornar False."""
        h = hash_password("senha-correta")
        assert verify_password("senha-errada", h) is False

    def test_verify_password_hash_invalido(self):
        """Hash inválido deve retornar False."""
        assert verify_password("qualquer-coisa", "hash-invalido") is False
        assert verify_password("qualquer-coisa", "") is False
        assert verify_password("qualquer-coisa", "formato-invalido") is False

    def test_verify_password_formato_invalido(self):
        """Hash com formato inválido deve retornar False."""
        assert verify_password("qualquer-coisa", "não-é-um-hash-valido") is False


class TestGerarTokenSessao:
    """Testes para gerar_token_sessao()."""

    def test_gerar_token_sessao_retorna_string_nao_vazia(self):
        """gerar_token_sessao deve retornar uma string não vazia."""
        token = gerar_token_sessao()
        assert isinstance(token, str)
        assert len(token) > 0

    def test_gerar_token_sessao_valores_diferentes(self):
        """Chamadas sucessivas devem gerar tokens diferentes."""
        t1 = gerar_token_sessao()
        t2 = gerar_token_sessao()
        assert t1 != t2

    def test_gerar_token_sessao_tamanho_razoavel(self):
        """Token deve ter tamanho razoável (não muito curto)."""
        token = gerar_token_sessao()
        assert len(token) >= 32  # 32 bytes -> ~43 chars base64url


class TestHashToken:
    """Testes para hash_token()."""

    def test_hash_token_retorna_string_hex(self):
        """hash_token deve retornar string hexadecimal."""
        token = "algum-token-aleatorio-123"
        resultado = hash_token(token)
        assert isinstance(resultado, str)
        # SHA-256 hex = 64 caracteres
        assert len(resultado) == 64
        assert all(c in "0123456789abcdef" for c in resultado)

    def test_hash_token_deterministico(self):
        """Mesmo token deve sempre gerar o mesmo hash."""
        token = "meu-token-secreto"
        h1 = hash_token(token)
        h2 = hash_token(token)
        assert h1 == h2

    def test_hash_token_tokens_diferentes_hashes_diferentes(self):
        """Tokens diferentes devem gerar hashes diferentes."""
        h1 = hash_token("token-a")
        h2 = hash_token("token-b")
        assert h1 != h2

    def test_hash_token_vazio(self):
        """Token vazio deve gerar hash vazio (SHA-256 de string vazia)."""
        h = hash_token("")
        assert isinstance(h, str)
        assert len(h) == 64  # SHA-256 de string vazia tem hash fixo