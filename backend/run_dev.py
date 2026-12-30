#!/usr/bin/env python
# noinspection PyUnresolvedReferences
import os

# Desenvolvimento explícito (AUD-01): sem isto o default é `producao` e o
# guard anti-defaults recusaria a subida com a credencial de banco local.
# Um PRINTGEST_ENV já definido no ambiente/.env do desenvolvedor prevalece.
os.environ.setdefault("PRINTGEST_ENV", "dev")

import uvicorn

from app.core.config import settings

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app", host=settings.api_host, port=settings.api_port, reload=True
    )
