# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-PrintGest-Commercial
"""main — Local API Service PrintGest.

Licenciamento por **chave de produto** (RedGest Contrato C): o lifespan inicia o
loop de revalidação online (dentro de `licensa_service`) e um middleware
transversal bloqueia escritas (POST/PUT/PATCH/DELETE) com HTTP 423 enquanto a
licença estiver sem ativação, revogada/bloqueada/expirada ou com a tolerância
esgotada (modo de leitura). Rotas de licença, autenticação e documentação ficam
sempre liberadas para permitir a tela de ativação.
"""

import asyncio
import logging
import os
import sys
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import api
from app.bootstrap import rodar_bootstrap
from app.core.config import settings
from app.core.log_seguranca import (
    _LOG_FORMAT,
    sanitizar,
)
from app.core.log_seguranca import (
    FiltroRequestId as _FiltroRequestId,
)
from app.core.log_seguranca import (
    request_id as _request_id,
)
from app.core.migrations import aplicar_migrations
from app.db import ao_falhar_banco
from app.services import financeiro_service, gating, licensa_service

logger = logging.getLogger("printgest")


def _configurar_logging() -> None:
    """Log detalhado e sanitizado em arquivo rotativo + console.

    - nível configurável por `PRINTGEST_LOG_NIVEL` (padrão INFO);
    - arquivo configurável por `PRINTGEST_LOG_ARQUIVO`
      (padrão `logs/printgest-api.log`);
    - todos os handlers recebem `request_id` e `FiltroSeguranca`;
    - idempotente: não duplica handlers já instalados por `run_server.py`.
    """
    from logging.handlers import RotatingFileHandler

    from app.core.log_seguranca import FiltroSeguranca

    root = logging.getLogger()
    nivel = os.environ.get("PRINTGEST_LOG_NIVEL", "INFO").upper()
    root.setLevel(getattr(logging, nivel, logging.INFO))

    filtros = (_FiltroRequestId(), FiltroSeguranca())
    formatador = logging.Formatter(_LOG_FORMAT)

    if not any(isinstance(h, logging.FileHandler) for h in root.handlers):
        caminho = Path(
            os.environ.get("PRINTGEST_LOG_ARQUIVO", "logs/printgest-api.log")
        )
        try:
            caminho.parent.mkdir(parents=True, exist_ok=True)
            arquivo = RotatingFileHandler(
                caminho,
                maxBytes=int(os.environ.get("PRINTGEST_LOG_MAX_MB", "5")) * 1024 * 1024,
                backupCount=int(os.environ.get("PRINTGEST_LOG_BACKUPS", "3")),
                encoding="utf-8",
            )
            arquivo.setFormatter(formatador)
            for filtro in filtros:
                arquivo.addFilter(filtro)
            root.addHandler(arquivo)
        except OSError:
            pass  # log é best-effort: disco cheio/permissão não derruba a API

    if not any(
        isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
        for h in root.handlers
    ):
        console = logging.StreamHandler(
            stream=sys.stderr or open(os.devnull, "w")  # noqa: SIM115 - stream vivo
        )
        console.setFormatter(formatador)
        for filtro in filtros:
            console.addFilter(filtro)
        root.addHandler(console)

    # Handlers criados antes (ex.: run_server.py) também precisam dos filtros.
    for handler in root.handlers:
        if not any(isinstance(f, FiltroSeguranca) for f in handler.filters):
            handler.addFilter(FiltroSeguranca())
        if not any(isinstance(f, _FiltroRequestId) for f in handler.filters):
            handler.addFilter(_FiltroRequestId())
        handler.setFormatter(formatador)

    # Uvicorn usa loggers próprios com `propagate=False` e handlers apontando
    # para stdout/stderr — que o daemon empacotado abre em DEVNULL. Sem isso,
    # access log e erros do servidor NUNCA chegam ao arquivo rotativo.
    for nome in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv = logging.getLogger(nome)
        uv.propagate = True
        if getattr(sys, "frozen", False):
            uv.handlers.clear()
        uv.setLevel(logging.INFO)


_configurar_logging()

_MSG_MODO_LEITURA = (
    "Sistema em modo de leitura: a licença está vencida, revogada ou ainda não "
    "foi ativada. As operações de alteração estão bloqueadas — ative a licença "
    "ou regularize a comunicação com o servidor de licenças."
)

# Em modo leitura só seguem livres: rotas de licença (para a tela de ativação e
# renovação), login/logout (usadas pela UI 1.x), autenticação de leitura (`/me`,
# já GET, mantido por clareza) e documentação. `/v1/auth/trocar-senha` é uma
# escrita e permanece bloqueada (423) no modo leitura.
_CAMINHOS_PERMITIDOS = (
    "/v1/auth/login",
    "/v1/auth/logout",
    "/v1/auth/me",
    # Simulador de preço: cálculo puro, não grava nada (guia de variações §11.9).
    "/v1/variacoes/preco/simular",
    "/v1/licenca",
    # RF-BK-05 (AUD-04): backup em QUALQUER estado de licença — executar e
    # rotacionar seguem livres no modo leitura; configurar/termo, não.
    "/v1/plataforma/backup/executar",
    "/v1/plataforma/backup/rotacionar",
    "/health",
    "/docs",
    "/redoc",
    "/openapi.json",
)


def _caminho_permitido(path: str) -> bool:
    return path.startswith(_CAMINHOS_PERMITIDOS)


# Banco (Neon) indisponível no startup — ex.: máquina sem internet. O daemon
# NÃO morre: sobe degradado, `/health` responde 503 e as rotas `/v1/*` são
# barradas com 503 até o retry em background reconectar (ver `_loop_banco`).
# motivo: None | "conexao" | "migracao" (schema do banco de outra versão).
_BANCO_DISPONIVEL: dict[str, bool | str | None] = {"ok": True, "motivo": None}


def _classificar_falha_banco(exc: BaseException) -> str:
    """'migracao' quando o banco respondeu mas o schema é de outra versão.

    O caso real (homologação 2026-12-20): banco migrado por um PrintGest
    mais novo e servidor rodando versão antiga → `Can't locate revision
    identified by '<rev>'`. Dizer "sem acesso ao banco / verifique a
    internet" nesse cenário manda o operador para o lado errado.
    """
    texto = str(exc).lower()
    if (
        "can't locate revision" in texto
        or "no such revision" in texto
        or "resolutionerror" in type(exc).__name__.lower()
        or "commanderror" in type(exc).__name__.lower()
    ):
        return "migracao"
    return "conexao"


def _msg_banco_indisponivel() -> str:
    """Mensagem do 503 nomeando o destino real (nunca credencial).

    Antes era texto fixo citando "Neon" mesmo para o PostgreSQL embarcado —
    suporte não pode confiar nela para saber qual banco caiu.
    """
    from urllib.parse import urlsplit

    host = (urlsplit(settings.database_url or "").hostname or "").lower()
    if _BANCO_DISPONIVEL.get("motivo") == "migracao":
        destino = f" ({host})" if host else ""
        return (
            "O banco de dados desta instalação está em uma versão mais nova "
            f"que a do servidor PrintGest{destino}: as migrações não são "
            "reconhecidas. Atualize o PrintGest deste computador para a "
            "versão mais recente e tente novamente."
        )
    if settings.pg_embarcado:
        return (
            "Servidor sem acesso ao banco de dados local (PostgreSQL "
            "embarcado). O sistema se reconecta sozinho quando ele voltar."
        )
    if host in {"127.0.0.1", "localhost", "::1"}:
        return (
            "Servidor sem acesso ao banco de dados local. "
            "O sistema se reconecta sozinho quando ele voltar."
        )
    return (
        f"Servidor sem acesso ao banco de dados ({host}). Verifique a "
        "internet neste computador e tente novamente — o sistema se "
        "reconecta sozinho."
    )


# Keep-alive falhou = banco caiu: derruba o flag já, sem esperar o _loop_banco.
ao_falhar_banco(lambda: _BANCO_DISPONIVEL.__setitem__("ok", False))


async def _loop_fechamento_automatico_caixa() -> None:
    """Fecha caixas abertos automaticamente às 23:00 (hora local) se não fechados."""
    ultimo_dia: date | None = None
    while True:
        try:
            agora = datetime.now()
            # Janela das 23:00 às 23:59: antes exigia minute == 0, então um
            # restart após 23:00:59 ou um event loop ocupado pulava o dia.
            if agora.hour == 23 and ultimo_dia != agora.date():
                from app.db import SessionLocal

                db = SessionLocal()
                try:
                    # 0.6.39: sem request não há filial de contexto — itera as
                    # filiais DESTE inquilino (o serviço aplica criterio_filial;
                    # banco compartilhado não fecha caixa de outra empresa).
                    # Modo legado (sem inquilino): filiais vazio → [None], que
                    # mantém o escopo aberto de antes.
                    from app.services import tenants

                    fechados = 0
                    filiais: list[int | None] = list(tenants.filiais_do_tenant(db)) or [
                        None
                    ]
                    for filial_id in filiais:
                        try:
                            fechados += financeiro_service.fechar_caixas_abertos_automaticamente(
                                db, filial_id=filial_id
                            )
                        except Exception:
                            db.rollback()
                            logger.exception(
                                "Falha no fechamento automático de caixa (filial=%s)",
                                filial_id,
                            )
                    ultimo_dia = agora.date()
                    if fechados:
                        logger.info(
                            "Fechamento automático de caixa às 23:00: %s caixa(s) fechado(s).",
                            fechados,
                        )
                finally:
                    db.close()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Falha no fechamento automático de caixa")
        await asyncio.sleep(30)


async def _loop_sync_agent() -> None:
    """Sync Agent (RF-SY-02): envia pendências em lote, com backoff.

    Roda fora da requisição; falha de rede nunca derruba o serviço nem afeta
    a operação local. Usa uma sessão de banco por ciclo.
    """
    from app.db import SessionLocal
    from app.services import consolidacao_service, sync_service
    from app.services.tenants import filiais_do_tenant

    falhas = 0
    await asyncio.sleep(10)  # dá tempo ao bootstrap/migrations
    while True:
        try:
            db = SessionLocal()
            try:
                for filial_id in filiais_do_tenant(db):
                    if not sync_service.configurado(db, filial_id):
                        continue
                    resultado = sync_service.sincronizar(db, filial_id=filial_id)
                    logger.info("sync_agent filial=%s %s", filial_id, resultado)
                    if resultado.get("ok"):
                        falhas = 0
                    else:
                        falhas += 1
                    # PRD v3.3 §5.3/§5.4: subida + descida no mesmo ciclo.
                    # Cada etapa é isolada: falha de uma não impede as outras.
                    for nome, acao in (
                        ("mestres", consolidacao_service.descer_mestres),
                        ("resolucoes", consolidacao_service.descer_resolucoes),
                    ):
                        try:
                            descida = acao(db, filial_id=filial_id)
                            logger.info(
                                "sync_agent filial=%s descida=%s %s",
                                filial_id,
                                nome,
                                descida,
                            )
                        except Exception:
                            logger.exception(
                                "sync_agent falha na descida %s (filial=%s)",
                                nome,
                                filial_id,
                            )
            finally:
                db.close()
        except asyncio.CancelledError:
            raise
        except Exception:
            falhas += 1
            logger.exception("Falha no Sync Agent")
        await asyncio.sleep(
            sync_service.backoff(falhas) if falhas else settings.sync_intervalo_segundos
        )


def _checar_banco() -> bool:
    """`SELECT 1` curto no banco operacional; `False` se não respondeu."""
    from sqlalchemy import text

    from app.db import SessionLocal

    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001 - falha aqui é o dado, não exceção
        return False
    finally:
        db.close()


def _reconectar_banco() -> None:
    """Migrations + bootstrap síncronos (thread dedicada do monitor)."""
    aplicar_migrations()
    rodar_bootstrap()


async def _loop_banco() -> None:
    """Monitor contínuo do banco: liga/desliga o modo degradado sozinho.

    Cobre os dois sentidos: startup offline (migrations ainda não rodaram —
    roda ao reconectar) e queda de rede com o daemon já no ar (o flag cai,
    `/health` vira 503 e `/v1/*` responde 503 imediato em vez de cada
    requisição esperar o timeout de conexão). Ao voltar, reconecta sem
    reiniciar o processo. A primeira checagem vem em ~10s (janela de boot a
    quente); depois, a cada 60s. Tudo em `to_thread`: SELECT/migrations
    síncronos não podem travar o event loop (nem o `/health`) por até 10s.
    """
    intervalo = 10
    while True:
        await asyncio.sleep(intervalo)
        intervalo = 60
        if await asyncio.to_thread(_checar_banco):
            if _BANCO_DISPONIVEL["ok"]:
                continue
            try:
                await asyncio.to_thread(_reconectar_banco)
            except Exception as exc:  # segue tentando a cada minuto
                _BANCO_DISPONIVEL["motivo"] = _classificar_falha_banco(exc)
                logger.exception(
                    "Banco respondeu, mas migrations/bootstrap falharam "
                    "(motivo=%s) — atualize o PrintGest se o banco for de "
                    "uma versão mais nova",
                    _BANCO_DISPONIVEL["motivo"],
                )
                continue
            _BANCO_DISPONIVEL["ok"] = True
            _BANCO_DISPONIVEL["motivo"] = None
            from app.db import iniciar_keepalive

            iniciar_keepalive()
            logger.info("Banco reconectado — daemon operacional novamente.")
        elif _BANCO_DISPONIVEL["ok"]:
            _BANCO_DISPONIVEL["ok"] = False
            _BANCO_DISPONIVEL["motivo"] = "conexao"
            logger.warning("Banco indisponível (sem internet?) — modo degradado ativo.")


async def _loop_backup_agendado() -> None:
    """AUD-04: backup diário no horário configurado por filial (RF-BK).

    Checa a cada minuto em thread (pg_dump bloqueante não trava o event
    loop); falha loga e tenta no próximo ciclo com espaçamento — nunca
    derruba o servidor. Roda também em modo leitura (RF-BK-05).
    """
    from app.db import SessionLocal
    from app.services import backup_service

    await asyncio.sleep(30)  # dá tempo ao bootstrap/migrations
    while True:
        try:

            def _ciclo() -> None:
                db = SessionLocal()
                try:
                    backup_service.executar_agendados(db)
                finally:
                    db.close()

            await asyncio.to_thread(_ciclo)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Falha no agendador de backup")
        await asyncio.sleep(max(10, settings.backup_intervalo_segundos))


@asynccontextmanager
async def lifespan(_: FastAPI):
    # P17: falha cedo quando defaults de desenvolvimento estão ativos em produção.
    settings.validar_producao()
    # P0 fail-closed (fora do try degradado): banco remoto sem tenant
    # resolvido não sobe — nada de modo legado global no Neon compartilhado.
    from app.services.tenants import exigir_tenant_para_banco_remoto

    exigir_tenant_para_banco_remoto()
    tarefa_banco = asyncio.create_task(_loop_banco())
    try:
        # Aplica migrations pendentes (idempotente) — evita drift de schema do banco.
        aplicar_migrations()
        # Fase 1: garantia de empresa/filial/admin de fábrica no primeiro start.
        rodar_bootstrap()
    except Exception as exc:  # offline não pode derrubar o daemon
        _BANCO_DISPONIVEL["motivo"] = _classificar_falha_banco(exc)
        logger.exception(
            "Banco indisponível no startup (motivo=%s) — subindo em modo "
            "degradado; reconexão automática em background.",
            _BANCO_DISPONIVEL["motivo"],
        )
        _BANCO_DISPONIVEL["ok"] = False
    # Mantém o banco (Neon) acordado: sem o ping, o scale-to-zero do compute
    # derrubava as conexões do pool após ~5 min parado e a primeira ação do
    # usuário esperava o cold start (lentidão ao salvar / sessão "perdida").
    from app.db import iniciar_keepalive

    if _BANCO_DISPONIVEL["ok"]:
        iniciar_keepalive()
    # Fase 4: mantém a licença renovada; sem ativação, apenas recalcula o modo.
    tarefa_renovacao = asyncio.create_task(licensa_service.loop_renovacao())
    tarefa_fechamento = asyncio.create_task(_loop_fechamento_automatico_caixa())
    # PRD v3.3: Sync Agent — esvazia o outbox para o Neon em background.
    tarefa_sync = asyncio.create_task(_loop_sync_agent())
    # AUD-04: backup agendado (desligado na suíte: os testes chamam o ciclo
    # direto; em produção é o default seguro ligado).
    tarefa_backup = (
        asyncio.create_task(_loop_backup_agendado())
        if settings.backup_agendador_habilitado
        and settings.env.strip().lower() != "test"
        else None
    )
    yield
    if tarefa_backup is not None:
        tarefa_backup.cancel()
    tarefa_sync.cancel()
    tarefa_fechamento.cancel()
    tarefa_renovacao.cancel()
    tarefa_banco.cancel()


# Docs/OpenAPI desligadas por padrão (AUD-01): ligam só em dev/test
# explícito ou com o opt-in PRINTGEST_DOCS_HABILITADAS=true. Numa instalação
# empacotada (LAN) o schema completo da API não precisa ser legível por
# qualquer máquina da rede sem sessão.
_docs_ligadas = settings.docs_habilitadas or settings.env.strip().lower() in {
    "dev",
    "test",
}
app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    lifespan=lifespan,
    docs_url="/docs" if _docs_ligadas else None,
    redoc_url="/redoc" if _docs_ligadas else None,
    openapi_url="/openapi.json" if _docs_ligadas else None,
)

# CORS explícito (P20): vazio por padrão (o desktop não é navegador); habilite por
# ambiente via PRINTGEST_CORS_ORIGINS quando houver cliente web.
if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )


def _contexto_auditoria() -> tuple[int | None, int | None]:
    """Filial/usuário do contexto preenchidos pelas dependencies."""
    from app.deps import filial_logada, usuario_logado

    return filial_logada.get(), usuario_logado.get()


@app.exception_handler(StarletteHTTPException)
async def _erro_http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Todo 4xx/5xx explícito vira uma linha detalhada no log."""
    filial, usuario = _contexto_auditoria()
    logger.error(
        "HTTP %s %s %s | filial=%s usuario=%s tipo=%s detail=%s",
        exc.status_code,
        request.method,
        request.url.path,
        filial,
        usuario,
        type(exc).__name__,
        sanitizar(exc.detail),
        exc_info=(type(exc), exc, exc.__traceback__) if exc.__traceback__ else None,
    )
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": jsonable_encoder(exc.detail)},
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(RequestValidationError)
async def _erro_validacao(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Erros 422 do Pydantic também são registrados com os campos afetados."""
    filial, usuario = _contexto_auditoria()
    detalhes = jsonable_encoder(sanitizar(exc.errors()))
    logger.error(
        "HTTP 422 %s %s | filial=%s usuario=%s tipo=RequestValidationError detail=%s",
        request.method,
        request.url.path,
        filial,
        usuario,
        detalhes,
    )
    return JSONResponse(status_code=422, content={"detail": detalhes})


@app.exception_handler(OperationalError)
async def _erro_banco_indisponivel(
    request: Request, exc: OperationalError
) -> JSONResponse:
    """Queda de conexão com o banco no meio da requisição vira 503, não 500.

    Cobre a janela em que o flag ainda está `True` (startup a quente, queda
    súbita): derruba o flag na hora para o middleware responder 503 imediato
    nas seguintes, e o `_loop_banco` religa sozinho ao reconectar.
    """
    _BANCO_DISPONIVEL["ok"] = False
    filial, usuario = _contexto_auditoria()
    logger.warning(
        "HTTP 503 %s %s | filial=%s usuario=%s motivo=banco_indisponivel "
        "tipo=%s erro=%s",
        request.method,
        request.url.path,
        filial,
        usuario,
        type(exc).__name__,
        sanitizar(str(exc)),
    )
    return JSONResponse(status_code=503, content={"detail": _msg_banco_indisponivel()})


@app.exception_handler(Exception)
async def _erro_nao_tratado(request: Request, exc: Exception) -> JSONResponse:
    """Envelope consistente; traceback sanitizado vai para o log."""
    filial, usuario = _contexto_auditoria()
    logger.exception(
        "HTTP 500 %s %s | filial=%s usuario=%s tipo=%s erro=%s",
        request.method,
        request.url.path,
        filial,
        usuario,
        type(exc).__name__,
        sanitizar(str(exc)),
        exc_info=(type(exc), exc, exc.__traceback__) if exc.__traceback__ else None,
    )
    return JSONResponse(
        status_code=500, content={"detail": "Erro interno do servidor."}
    )


# Gating por módulo ANTES do modo leitura no código: o modo leitura é a
# trava mais fundamental (licença) e, na pilha do Starlette, o ÚLTIMO
# middleware registrado é o mais externo — aqui ele roda primeiro.
@app.middleware("http")
async def _gating_modulos(request: Request, call_next):
    return await gating.controle_modulos(request, call_next)


@app.middleware("http")
async def controle_modo_leitura(request: Request, call_next):
    if request.method in {"GET", "HEAD", "OPTIONS"} or _caminho_permitido(
        request.url.path
    ):
        return await call_next(request)
    # AUD-02: só o bypass efetivo (dev/test explícito) libera a escrita.
    if (
        not settings.licenca_desabilitada_efetiva
        and licensa_service.ESTADO["modo_leitura"]
    ):
        filial, usuario = _contexto_auditoria()
        logger.warning(
            "HTTP 423 %s %s | filial=%s usuario=%s motivo=modo_leitura "
            "estado=%s detail=%s",
            request.method,
            request.url.path,
            filial,
            usuario,
            licensa_service.ESTADO.get("modo_leitura"),
            sanitizar(_MSG_MODO_LEITURA),
        )
        return JSONResponse(
            status_code=423,
            content={"detail": _MSG_MODO_LEITURA},
        )
    return await call_next(request)


@app.middleware("http")
async def banco_indisponivel(request: Request, call_next):
    """Offline: `/v1/*` responde 503 imediato (sem esperar timeout de conexão).

    `/health` e a documentação seguem livres para o diagnóstico de conexão.
    """
    if not _BANCO_DISPONIVEL["ok"] and request.url.path.startswith("/v1/"):
        logger.warning(
            "HTTP 503 %s %s | motivo=banco_indisponivel",
            request.method,
            request.url.path,
        )
        return JSONResponse(
            status_code=503,
            content={"detail": _msg_banco_indisponivel()},
        )
    return await call_next(request)


@app.middleware("http")
async def contexto_requisicao(request: Request, call_next):
    """Correlaciona a requisição (X-Request-ID) e aplica security headers (P15/P20)."""
    rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex
    token = _request_id.set(rid)
    inicio = time.perf_counter()
    try:
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
        )
        logger.info(
            "%s %s -> %s (%.1f ms)",
            request.method,
            request.url.path,
            response.status_code,
            (time.perf_counter() - inicio) * 1000,
        )
        return response
    finally:
        _request_id.reset(token)


app.include_router(api)


@app.get("/health")
def health():
    """Saúde mínima + identificadores para a tela de conexão (RF-LAN-42).

    O pin do certificado é público (hash do certificado) e permite que o
    instalador da estação configure a confiança sem ler a chave privada.
    Sem banco (offline), responde **503 degradado**: processo no ar, dados fora.
    """
    if not _BANCO_DISPONIVEL["ok"]:
        return JSONResponse(
            status_code=503,
            content={
                "status": "degraded",
                "banco_disponivel": False,
                "service": settings.app_name,
                "version": settings.version,
                "api_version": "v1",
            },
        )
    from pathlib import Path

    from app.services import backup_service

    dados = {
        "status": "ok",
        "banco_disponivel": True,
        "service": settings.app_name,
        "version": settings.version,
        "api_version": "v1",
        # AUD-04/RF-DB: só o nível do disco (sem caminho nem tamanhos no
        # endpoint público); detalhe fica no diagnóstico autenticado.
        "disco_nivel": backup_service.estado_disco(Path.cwd())["nivel"],
    }
    if settings.tls_habilitado:
        from app.core.tls_local import garantir_certificado

        dados["tls_pin"] = garantir_certificado(
            diretorio=settings.tls_diretorio or None
        ).pin
    return dados
