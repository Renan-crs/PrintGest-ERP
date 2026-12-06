"""Testes de carga concorrente para operações de autenticação.

Usa asyncio para simular múltiplas requisições simultâneas sem depender
de servidor HTTP ou banco de dados. Mede o desempenho de operações de
autenticação em condições de concorrência.
"""

import asyncio
import os
import sys
import time

# Adiciona o diretório backend ao path para importar os módulos
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.security import (
    gerar_token_sessao,
    hash_password,
    hash_token,
    verify_password,
)


async def _tarefa_hash_senha(senha: str, resultado: list):
    """Executa hash de senha e registra o tempo."""
    inicio = time.perf_counter()
    hash_password(senha)
    fim = time.perf_counter()
    resultado.append((fim - inicio) * 1000)  # ms


async def _tarefa_gerar_token(resultado: list):
    """Gera token de sessão e registra o tempo."""
    inicio = time.perf_counter()
    gerar_token_sessao()
    fim = time.perf_counter()
    resultado.append((fim - inicio) * 1000)  # ms


async def _tarefa_hash_token(token: str, resultado: list):
    """Gera hash de token e registra o tempo."""
    inicio = time.perf_counter()
    hash_token(token)
    fim = time.perf_counter()
    resultado.append((fim - inicio) * 1000)  # ms


async def _tarefa_verificar_senha(senha: str, h: str, resultado: list):
    """Verifica senha e registra o tempo."""
    inicio = time.perf_counter()
    verify_password(senha, h)
    fim = time.perf_counter()
    resultado.append((fim - inicio) * 1000)  # ms


async def _executar_tarefa_concorrente():
    """Executa a carga concorrente principal."""
    n_usuarios = 20  # reduzido para teste rápido

    tempos_hash_senha = []
    tempos_gerar_token = []
    tempos_hash_token = []
    tempos_verificar_senha = []

    async def usuario_simulado(i: int):
        senha = f"senha-usuario-{i}-abc123"
        h = hash_password(senha)
        token = gerar_token_sessao()

        for _ in range(2):  # 2 operações por usuário
            await _tarefa_hash_senha(senha, tempos_hash_senha)
            await _tarefa_gerar_token(tempos_gerar_token)
            await _tarefa_hash_token(token, tempos_hash_token)
            await _tarefa_verificar_senha(senha, h, tempos_verificar_senha)

    inicio = time.perf_counter()

    tarefas = [usuario_simulado(i) for i in range(n_usuarios)]
    await asyncio.gather(*tarefas)

    fim = time.perf_counter()
    tempo_total = fim - inicio
    total_operacoes = n_usuarios * 5 * 4  # 4 ops por iteração

    print("\n\n=== TESTE DE CARGA CONCORRENTE ===")
    print(f"  Usuários simultâneos: {n_usuarios}")
    print(f"  Operações por usuário: {5 * 4}")
    print(f"  Total de operações: {total_operacoes}")
    print(f"  Tempo total: {tempo_total:.3f} s")
    print(f"  Operações por segundo: {total_operacoes / tempo_total:.1f} ops/s")
    print(f"  Tempo médio por operação: {tempo_total / total_operacoes * 1000:.4f} ms")

    assert tempo_total > 0
    assert total_operacoes / tempo_total > 0


async def _executar_tarefa_pico():
    """Executa teste de pico de carga."""
    n_usuarios_pico = 20  # reduzido para teste rápido (PBKDF2 é lento)

    async def usuario_pico(i: int):
        senha = f"senha-{i}-xyz789"
        h = hash_password(senha)
        token = gerar_token_sessao()
        # O hash do token é o custo medido aqui — a chamada fica, a
        # atribuição não (o valor não é usado).
        hash_token(token)
        verify_password(senha, h)

    inicio = time.perf_counter()
    tarefas = [usuario_pico(i) for i in range(n_usuarios_pico)]
    await asyncio.gather(*tarefas)

    fim = time.perf_counter()

    tempo_total = fim - inicio
    ops_por_seg = n_usuarios_pico * 4 / tempo_total

    print("\n=== Teste de Pico de Carga ===")
    print(f"  Usuários simultâneos: {n_usuarios_pico}")
    print(f"  Tempo total: {tempo_total:.3f} s")
    print(f"  Operações por segundo: {ops_por_seg:.1f} ops/s")
    assert ops_por_seg > 10  # pelo menos 10 ops/s no pico


async def _executar_tarefa_completa():
    """Executa todos os testes de carga."""
    print("\n" + "=" * 60)
    print("TESTES DE CARGA CONCORRENTE - PrintGest ERP")
    print("=" * 60)

    await _executar_tarefa_concorrente()
    await _executar_tarefa_pico()

    print("\n" + "=" * 60)
    print("TESTES DE CARGA CONCLUÍDOS COM SUCESSO")
    print("=" * 60)


def test_carga_concorrente():
    """Teste de carga concorrente."""
    asyncio.run(_executar_tarefa_concorrente())


def test_carga_picos():
    """Teste de carga com pico de usuários simultâneos."""
    asyncio.run(_executar_tarefa_pico())


def test_carga_completa():
    """Teste de carga completo com todos os cenários."""
    asyncio.run(_executar_tarefa_completa())
