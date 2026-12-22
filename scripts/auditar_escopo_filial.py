"""Auditoria: funções de serviço que filtram `filial_id == filial_id`.

Lista as funções cujo `filial_id` (vindo da API como `FilialDep`, portanto
podendo ser NULO para o gestor/matriz) é comparado com `==` — comparação que
nunca casa com NULL e devolve vazio.
"""

import ast
import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parent.parent
BACKEND = RAIZ / "backend" / "app"
SERVICES = BACKEND / "services"
API = BACKEND / "api"

# Funções chamadas pela API com `filial_id=filial` (FilialDep).
chamadas_api: dict[str, set[str]] = {}
for arquivo in sorted(API.glob("*.py")):
    texto = arquivo.read_text(encoding="utf-8")
    for match in re.finditer(
        r"(\w+)\.(\w+)\([^)]*filial_id\s*=\s*filial\b", texto, re.S
    ):
        chamadas_api.setdefault(match.group(1), set()).add(match.group(2))

print("== Funções de serviço com `filial_id == <coluna>` ==")
print(f"(chamadas pela API com FilialDep: {len(chamadas_api)} serviços)\n")

total = 0
for arquivo in sorted(SERVICES.glob("*.py")):
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    for no in ast.walk(arvore):
        if not isinstance(no, ast.FunctionDef):
            continue
        params = {a.arg for a in no.args.args + no.args.kwonlyargs}
        if "filial_id" not in params:
            continue
        # Procura `algo.filial_id == filial_id` dentro da função.
        achados = []
        for sub in ast.walk(no):
            if isinstance(sub, ast.Compare) and isinstance(sub.left, ast.Attribute):
                if sub.left.attr != "filial_id":
                    continue
                for comp in sub.comparators:
                    if isinstance(comp, ast.Name) and comp.id == "filial_id":
                        achados.append(sub.lineno)
        if not achados:
            continue
        nome = f"{arquivo.stem}.{no.name}"
        via_api = nome.split(".")[0] in chamadas_api and no.name in chamadas_api.get(
            nome.split(".")[0], set()
        )
        total += 1
        marca = "VIA API " if via_api else "interna"
        linhas = ",".join(str(n) for n in sorted(set(achados)))
        print(f"  [{marca}] {nome:52s} L{linhas}")

print(f"\nTotal de funções afetadas: {total}")
