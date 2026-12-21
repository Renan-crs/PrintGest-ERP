"""Diagnóstico: ler o cofre local e mostrar o tenant resolvido."""
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "backend"))

from app.core import cofre_maquina  # noqa: E402

material = cofre_maquina.ler()
print("cofre lido:", material)

from app.services import tenants  # noqa: E402

print("cnpj_do_tenant():", tenants.cnpj_do_tenant())
