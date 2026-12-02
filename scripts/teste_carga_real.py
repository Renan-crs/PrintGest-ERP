"""Teste de carga REAL contra o Local API Service (FastAPI + PostgreSQL).

Diferente de tests/test_carga_concorrente.py (que mede apenas operações
criptográficas em memória), este script exercita o servidor HTTP de verdade:

  1. GET  /health                       (disponibilidade)
  2. POST /v1/auth/login                (autenticação com PBKDF2 + banco)
  3. GET  /v1/auth/me                   (autenticação em cada requisição)
  4. GET  /v1/produtos                  (consulta ao banco)
  5. GET  /v1/clientes                  (consulta ao banco)
  6. GET  /v1/os                        (consulta ao banco)

Uso:
    backend/.venv/Scripts/python.exe scripts/teste_carga_real.py \
        --url http://127.0.0.1:8000 --usuarios 10 --requisicoes 5

A senha do admin é lida de backend/.env (PRINTGEST_ADMIN_INICIAL_SENHA) ou
da variável de ambiente, e nunca é impressa. Nenhum dado é alterado: todas
as requisições de carga são GET (somente leitura).
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

RAIZ = Path(__file__).resolve().parent.parent
ENV_BACKEND = RAIZ / "backend" / ".env"

ENDPOSES_LEITURA = (
    "/v1/auth/me",
    "/v1/produtos",
    "/v1/clientes",
    "/v1/os",
)


def _senha_admin(env_file: Path | None = None) -> str:
    """Lê a senha do admin do ambiente ou de um .env (sem imprimir)."""
    if os.environ.get("PRINTGEST_CARGA_SENHA"):
        return os.environ["PRINTGEST_CARGA_SENHA"]
    origem = env_file or ENV_BACKEND
    if origem and origem.exists():
        for linha in origem.read_text(encoding="utf-8").splitlines():
            if linha.startswith("PRINTGEST_ADMIN_INICIAL_SENHA="):
                return linha.split("=", 1)[1].strip().strip('"').strip("'")
    if os.environ.get("PRINTGEST_ADMIN_INICIAL_SENHA"):
        return os.environ["PRINTGEST_ADMIN_INICIAL_SENHA"]
    return "admin123"


def _percentil(valores: list[float], fracao: float) -> float:
    if not valores:
        return 0.0
    ordenados = sorted(valores)
    return ordenados[min(len(ordenados) - 1, int(len(ordenados) * fracao))]


def _usuario(
    base_url: str, id_usuario: int, requisicoes: int, senha: str, login: str
) -> dict:
    """Simula um usuário: faz login e repete requisições autenticadas."""
    resultados: list[dict] = []
    with httpx.Client(base_url=base_url, timeout=20.0, follow_redirects=True) as client:
        # Login (uma vez por usuário, como no uso real).
        inicio = time.perf_counter()
        try:
            resp = client.post(
                "/v1/auth/login", json={"login": login, "senha": senha}
            )
            latencia = (time.perf_counter() - inicio) * 1000
            if resp.status_code != 200:
                return {
                    "id": id_usuario,
                    "resultados": [
                        {
                            "endpoint": "/v1/auth/login",
                            "status": resp.status_code,
                            "ms": latencia,
                            "erro": resp.text[:200],
                        }
                    ],
                    "token": None,
                }
            token = resp.json()["data"]["token"]
            resultados.append(
                {"endpoint": "/v1/auth/login", "status": 200, "ms": latencia}
            )
        except Exception as exc:  # noqa: BLE001 - relatório de carga
            return {
                "id": id_usuario,
                "resultados": [
                    {
                        "endpoint": "/v1/auth/login",
                        "status": 0,
                        "ms": (time.perf_counter() - inicio) * 1000,
                        "erro": repr(exc),
                    }
                ],
                "token": None,
            }

        headers = {"Authorization": f"Bearer {token}"}
        for i in range(requisicoes):
            endpoint = ENDPOSES_LEITURA[i % len(ENDPOSES_LEITURA)]
            inicio = time.perf_counter()
            try:
                resp = client.get(endpoint, headers=headers)
                resultados.append(
                    {
                        "endpoint": endpoint,
                        "status": resp.status_code,
                        "ms": (time.perf_counter() - inicio) * 1000,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                resultados.append(
                    {
                        "endpoint": endpoint,
                        "status": 0,
                        "ms": (time.perf_counter() - inicio) * 1000,
                        "erro": repr(exc),
                    }
                )
    return {"id": id_usuario, "resultados": resultados, "token": token}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--usuarios", type=int, default=10)
    parser.add_argument("--requisicoes", type=int, default=5)
    parser.add_argument("--p95-max-ms", type=float, default=2000.0)
    parser.add_argument("--login", default="admin")
    parser.add_argument(
        "--env-file",
        type=Path,
        default=None,
        help="Arquivo .env de onde ler PRINTGEST_ADMIN_INICIAL_SENHA",
    )
    args = parser.parse_args()

    base_url = args.url.rstrip("/")
    print("=" * 70)
    print("TESTE DE CARGA REAL - PrintGest ERP (FastAPI + PostgreSQL)")
    print("=" * 70)
    print(f"  URL: {base_url}")
    print(f"  Usuários simultâneos: {args.usuarios}")
    print(f"  Requisições por usuário (após login): {args.requisicoes}")

    # Pré-condição: servidor no ar.
    try:
        resp = httpx.get(f"{base_url}/health", timeout=10.0)
        if resp.status_code != 200:
            print(f"[FALHA] /health retornou {resp.status_code}: {resp.text[:200]}")
            return 1
        print(f"  /health: {resp.status_code} {resp.json()}")
    except Exception as exc:  # noqa: BLE001
        print(f"[FALHA] servidor indisponível: {exc!r}")
        return 1

    senha = _senha_admin(args.env_file)
    inicio_geral = time.perf_counter()
    todos: list[dict] = []
    with ThreadPoolExecutor(max_workers=args.usuarios) as pool:
        futuros = [
            pool.submit(_usuario, base_url, i, args.requisicoes, senha, args.login)
            for i in range(args.usuarios)
        ]
        for futuro in as_completed(futuros):
            todos.extend(futuro.result()["resultados"])
    tempo_total = time.perf_counter() - inicio_geral

    por_endpoint: dict[str, list[dict]] = {}
    for item in todos:
        por_endpoint.setdefault(item["endpoint"], []).append(item)

    print("\n" + "-" * 70)
    print(f"{'ENDPOINT':<28} {'REQS':>6} {'FALHAS':>7} {'MÉDIA':>9} {'P95':>9} {'P99':>9}")
    print("-" * 70)
    falhas_totais = 0
    for endpoint, itens in por_endpoint.items():
        latencias = [i["ms"] for i in itens]
        falhas = sum(1 for i in itens if not (200 <= i["status"] < 300))
        falhas_totais += falhas
        print(
            f"{endpoint:<28} {len(itens):>6} {falhas:>7} "
            f"{statistics.mean(latencias):>8.1f}ms "
            f"{_percentil(latencias, 0.95):>8.1f}ms "
            f"{_percentil(latencias, 0.99):>8.1f}ms"
        )
        for item in itens:
            if item.get("erro"):
                print(f"    erro: {item['endpoint']} -> {item['erro']}")

    todas_latencias = [i["ms"] for i in todos]
    p95_geral = _percentil(todas_latencias, 0.95)
    print("-" * 70)
    print(f"  Total de requisições: {len(todos)}")
    print(f"  Falhas: {falhas_totais}")
    print(f"  Tempo total: {tempo_total:.3f} s")
    print(f"  Throughput: {len(todos) / tempo_total:.1f} req/s")
    print(f"  Latência média: {statistics.mean(todas_latencias):.1f} ms")
    print(f"  P95 geral: {p95_geral:.1f} ms")
    print(f"  P99 geral: {_percentil(todas_latencias, 0.99):.1f} ms")

    logins_ok = sum(
        1
        for i in todos
        if i["endpoint"] == "/v1/auth/login" and i["status"] == 200
    )
    if logins_ok == 0:
        print("[FALHA] nenhum login bem-sucedido (credenciais inválidas?)")
        return 1
    if falhas_totais:
        print(f"[FALHA] {falhas_totais} requisição(ões) falharam")
        return 1
    if p95_geral > args.p95_max_ms:
        print(f"[FALHA] P95 {p95_geral:.1f}ms acima do limite {args.p95_max_ms:.0f}ms")
        return 1

    print("\n[OK] Teste de carga real concluído: 0 falhas, SLA de latência atendido.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
