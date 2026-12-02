"""Testes de carga para operações de segurança (sem depender de banco de dados).

Mede o desempenho de operações criptográficas e de geração de tokens:
- Hash de senha (PBKDF2)
- Geração de token de sessão
- Hash de token
- Verificação de senha
"""

import time
import statistics
from decimal import Decimal

from app.core.security import (
    hash_password,
    verify_password,
    gerar_token_sessao,
    hash_token,
)


def medir_tempo(funcao, *args, repeticoes=100):
    """Mede o tempo médio de execução de uma função."""
    tempos = []
    for _ in range(repeticoes):
        inicio = time.perf_counter()
        funcao(*args)
        fim = time.perf_counter()
        tempos.append((fim - inicio) * 1000)  # milissegundos
    return {
        "media_ms": statistics.mean(tempos),
        "mediana_ms": statistics.median(tempos),
        "min_ms": min(tempos),
        "max_ms": max(tempos),
        "p95_ms": sorted(tempos)[int(len(tempos) * 0.95)],
        "total_ms": sum(tempos),
    }


class TestCargaHashSenha:
    """Testes de carga para hash de senha (PBKDF2 com 200.000 iterações)."""

    def test_hash_senha_desempenho(self):
        """Mede o tempo médio de hash de senha."""
        resultado = medir_tempo(hash_password, "senha-teste-123", repeticoes=50)
        print(f"\n\n=== Hash de Senha (PBKDF2 200k iterações) ===")
        print(f"  Média:   {resultado['media_ms']:.2f} ms")
        print(f"  Mediana: {resultado['mediana_ms']:.2f} ms")
        print(f"  Mín:     {resultado['min_ms']:.2f} ms")
        print(f"  Máx:     {resultado['max_ms']:.2f} ms")
        print(f"  P95:     {resultado['p95_ms']:.2f} ms")
        print(f"  Total:   {resultado['total_ms']:.2f} ms")
        # Deve conseguir pelo menos 10 hashs por segundo
        assert resultado["media_ms"] < 1000  # menos de 1 segundo por hash


class TestGeracaoToken:
    """Testes de carga para geração de token de sessão."""

    def test_gerar_token_desempenho(self):
        """Mede o tempo médio de geração de token."""
        resultado = medir_tempo(gerar_token_sessao, repeticoes=1000)
        print(f"\n\n=== Geração de Token de Sessão ===")
        print(f"  Média:   {resultado['media_ms']:.4f} ms")
        print(f"  Mediana: {resultado['mediana_ms']:.4f} ms")
        print(f"  Mín:     {resultado['min_ms']:.4f} ms")
        print(f"  Máx:     {resultado['max_ms']:.4f} ms")
        print(f"  P95:     {resultado['p95_ms']:.4f} ms")
        print(f"  Total:   {resultado['total_ms']:.4f} ms")
        # Deve conseguir gerar pelo menos 1000 tokens por segundo
        assert resultado["media_ms"] < 1.0  # menos de 1ms por token


class TestHashToken:
    """Testes de carga para hash de token."""

    def test_hash_token_desempenho(self):
        """Mede o tempo médio de hash de token."""
        token = gerar_token_sessao()
        resultado = medir_tempo(hash_token, token, repeticoes=1000)
        print(f"\n\n=== Hash de Token (SHA-256) ===")
        print(f"  Média:   {resultado['media_ms']:.4f} ms")
        print(f"  Mediana: {resultado['mediana_ms']:.4f} ms")
        print(f"  Mín:     {resultado['min_ms']:.4f} ms")
        print(f"  Máx:     {resultado['max_ms']:.4f} ms")
        print(f"  P95:     {resultado['p95_ms']:.4f} ms")
        print(f"  Total:   {resultado['total_ms']:.4f} ms")
        assert resultado["media_ms"] < 1.0  # menos de 1ms por hash


class TestVerificarSenha:
    """Testes de carga para verificação de senha."""

    def test_verificar_senha_desempenho(self):
        """Mede o tempo médio de verificação de senha."""
        senha = "senha-teste-12345"
        h = hash_password(senha)
        resultado = medir_tempo(verify_password, senha, h, repeticoes=100)
        print(f"\n\n=== Verificação de Senha (PBKDF2 200k iterações) ===")
        print(f"  Média:   {resultado['media_ms']:.2f} ms")
        print(f"  Mediana: {resultado['mediana_ms']:.2f} ms")
        print(f"  Mín:     {resultado['min_ms']:.2f} ms")
        print(f"  Máx:     {resultado['max_ms']:.2f} ms")
        print(f"  P95:     {resultado['p95_ms']:.2f} ms")
        print(f"  Total:   {resultado['total_ms']:.2f} ms")
        assert resultado["media_ms"] < 1000  # menos de 1s por verificação


class TestCargaMista:
    """Teste de carga misto simulando uso real."""

    def test_carga_mista_autenticacao(self):
        """Simula carga mista: gerar tokens, gerar hashes, verificar senhas."""
        import time as t

        inicio = t.perf_counter()
        n_operacoes = 0

        for i in range(50):
            # Gerar token
            token = gerar_token_sessao()
            # Hash do token
            h = hash_token(token)
            # Hash de senha
            h2 = hash_password(f"senha-{i}")
            # Verificar senha
            verify_password(f"senha-{i}", h2)
            n_operacoes += 4  # 4 operações por iteração

        fim = t.perf_counter()
        tempo_total = fim - inicio
        ops_por_seg = n_operacoes / tempo_total

        print(f"\n\n=== Carga Mista de Autenticação ===")
        print(f"  Operações:   {n_operacoes}")
        print(f"  Tempo total: {tempo_total:.3f} s")
        print(f"  Ops/seg:     {ops_por_seg:.1f} ops/s")
        print(f"  ms/op:       {tempo_total / n_operacoes * 1000:.4f} ms/op")

        assert n_operacoes > 0
        assert ops_por_seg > 10  # pelo menos 10 operações por segundo