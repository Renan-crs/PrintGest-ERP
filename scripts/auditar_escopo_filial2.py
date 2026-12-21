"""Auditoria 2: as funções afetadas têm `db` em escopo?

Lista as funções com `filial_id == <coluna>` e indica se recebem `db`.
"""

import ast
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parent.parent
SERVICES = RAIZ / "backend" / "app" / "services"

sem_db = []
com_db = []
for arquivo in sorted(SERVICES.glob("*.py")):
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    for no in ast.walk(arvore):
        if not isinstance(no, ast.FunctionDef):
            continue
        params = {a.arg for a in no.args.args + no.args.kwonlyargs}
        if "filial_id" not in params:
            continue
        achados = False
        for sub in ast.walk(no):
            if isinstance(sub, ast.Compare) and isinstance(sub.left, ast.Attribute):
                if sub.left.attr != "filial_id":
                    continue
                for comp in sub.comparators:
                    if isinstance(comp, ast.Name) and comp.id == "filial_id":
                        achados = True
        if not achados:
            continue
        registro = (arquivo.name, no.name, no.lineno)
        if "db" in params:
            com_db.append(registro)
        else:
            sem_db.append(registro)

print(f"COM db ({len(com_db)}):")
for arquivo, nome, linha in com_db:
    print(f"  {arquivo}:{linha} {nome}")
print(f"\nSEM db ({len(sem_db)}):")
for arquivo, nome, linha in sem_db:
    print(f"  {arquivo}:{linha} {nome}")
