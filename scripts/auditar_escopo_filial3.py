"""Auditoria 3: funções que MISTURAM escopo amplo (leitura) e filial de gravação.

Sinaliza o bug "divergência read/write": a leitura usa
`criterio_filial` (IN de todas as filiais do tenant, para o gestor) e a
escrita usa `filial_de_gravacao` (matriz do tenant) — o saldo lido pode não
ser o saldo alterado.
"""

import ast
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parent.parent
BACKEND = RAIZ / "backend" / "app"

achados = []
for arquivo in sorted(BACKEND.rglob("*.py")):
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    for no in ast.walk(arvore):
        if not isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        usa_criterio = False
        usa_gravacao = False
        for sub in ast.walk(no):
            if isinstance(sub, ast.Call):
                func = sub.func
                nome = (
                    func.attr
                    if isinstance(func, ast.Attribute)
                    else getattr(func, "id", "")
                )
                if nome == "criterio_filial":
                    usa_criterio = True
                elif nome == "filial_de_gravacao":
                    usa_gravacao = True
        if usa_criterio and usa_gravacao:
            achados.append((arquivo.relative_to(RAIZ), no.name, no.lineno))

print(f"Funções que misturam criterio_filial + filial_de_gravacao: {len(achados)}")
for arquivo, nome, linha in achados:
    print(f"  {arquivo}:{linha} {nome}")
