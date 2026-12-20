#!/usr/bin/env python
"""Entry point do Local API Service para o executável empacotado (PyInstaller).

Diferente do `run_dev.py` (desenvolvimento, com reload), este arquivo prepara o
ambiente da instalação antes de servir:

1. Carrega o `.env` ao lado do **executável** no `os.environ` — o pydantic
   resolve `env_file=".env"` pelo CWD, e o CWD de um atalho do menu Iniciar não
   é garantido. Variáveis de ambiente reais continuam vencendo o arquivo.
2. Usa Neon Database (PostgreSQL gerenciado em nuvem) quando
   `PRINTGEST_PG_EMBARCADO=false` - não há PostgreSQL embarcado desde v0.3.5.
3. Registra log em arquivo (`logs/printgest-api.log` ao lado do exe) quando
   congelado — sem console, o log em arquivo é o único rastro de diagnóstico.
4. Serve o app via uvicorn (sem reload), no host/porta das configurações.
"""

from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

_LIGADO = {"1", "true", "yes", "on", "sim"}


def _carregar_env_do_executavel() -> dict[str, str]:
    """Injeta o `.env` ao lado do exe no ambiente (só chaves ainda não definidas).

    Devolve o mapa do arquivo para o chamador distinguir o que é do serviço
    do que foi herdado do processo pai (desktop).
    """
    if not getattr(sys, "frozen", False):
        return {}
    ini = Path(sys.executable).resolve().parent / ".env"
    if not ini.exists():
        return {}
    pares: dict[str, str] = {}
    for linha in ini.read_text(encoding="utf-8-sig").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, _, valor = linha.partition("=")
        pares[chave.strip()] = valor.strip()
        os.environ.setdefault(chave.strip(), valor.strip())
    return pares


def _expurgar_estacao_herdada(pares_do_arquivo: dict[str, str]) -> None:
    """Modo estação NÃO se herda do desktop pai no serviço empacotado.

    O desktop carrega o SEU `.env` (de estação, se este PC já foi estação)
    no próprio ambiente e o passa ao filho ao subir o daemon — o serviço
    então forçava bind em loopback (`resolver_host`) mesmo sendo o servidor
    (diagnóstico mostrava 0.0.0.0, mas ninguém conectava). No exe instalado,
    quem manda é o `.env` ao lado do PrintGestAPI.exe: sem as chaves de
    estação nele, elas saem do ambiente herdado.
    """
    if not getattr(sys, "frozen", False):
        return
    for chave in ("PRINTGEST_API_URL", "PRINTGEST_MODO_ESTACAO"):
        if chave not in pares_do_arquivo:
            os.environ.pop(chave, None)


def _garantir_streams() -> None:
    """Evita `sys.stderr=None` em binário windowed (PyInstaller console=False)."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115


def _anexar_log_em_arquivo() -> None:
    """Copia os logs para `logs/printgest-api.log` (rotativo, até 5 MB × 3).

    Chamado ANTES de `basicConfig()` e de `import app.main`: com o FileHandler
    já instalado, nenhum StreamHandler aponta para um `stderr` inexistente —
    é o pré-requisito para trocar o spec do daemon para `console=False`.
    """
    from app.core.log_seguranca import (
        _LOG_FORMAT,
        FiltroRequestId,
        FiltroSeguranca,
    )

    if not getattr(sys, "frozen", False):
        return
    try:
        pasta = Path(sys.executable).resolve().parent / "logs"
        pasta.mkdir(exist_ok=True)
        manipulador = RotatingFileHandler(
            pasta / "printgest-api.log",
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        manipulador.setFormatter(logging.Formatter(_LOG_FORMAT))
        manipulador.addFilter(FiltroRequestId())
        manipulador.addFilter(FiltroSeguranca())
        logging.getLogger().addHandler(manipulador)
    except OSError:
        pass  # disco cheio/permissão: o serviço segue — log é best-effort


def _log_configuracao_inicial() -> None:
    """Log da configuração de inicialização para diagnóstico."""
    logger = logging.getLogger("printgest")
    logger.info(
        "=== PrintGest API Service v%s ===",
        logging.getLogger("app.core.config")
        .__dict__.get("settings", {})
        .get("version", "unknown"),
    )
    logger.info(
        "Modo: %s",
        "Neon Database"
        if not getattr(sys, "frozen", False)
        or __import__("os").environ.get("PRINTGEST_PG_EMBARCADO", "false").lower()
        != "true"
        else "PostgreSQL embarcado",
    )
    logger.info(
        "Banco de dados: %s", "Neon Cloud" if getattr(sys, "frozen", False) else "Local"
    )


def resolver_host(api_host: str, *, modo_estacao: bool = False) -> str:
    """Host do uvicorn — **fail-closed**.

    Só abre para a rede local (`0.0.0.0`) quando o operador configurou
    EXPLICITAMENTE `PRINTGEST_API_HOST=0.0.0.0` (é o que o instalador grava
    quando a opção "servidor atende estações na rede" está marcada).

    Antes, a AUSÊNCIA da variável no `os.environ` virava `0.0.0.0` — e em
    desenvolvimento o `.env` NÃO é carregado no `os.environ`, então até o
    dev expunha a API (login, licença, `/docs`) para toda a rede local.
    """
    if modo_estacao:
        # Estação não tem daemon: se algum for iniciado, só local.
        return "127.0.0.1"
    return (api_host or "").strip() or "127.0.0.1"


def main() -> None:
    _expurgar_estacao_herdada(_carregar_env_do_executavel())
    _garantir_streams()

    # Log em arquivo PRIMEIRO: basicConfig() não acrescenta StreamHandler
    # quando a raiz já tem handler, e `import app.main` respeita isso.
    _anexar_log_em_arquivo()
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger("printgest")
    logger.info("PrintGest API Service inicializando...")

    import uvicorn

    from app.core.config import settings

    # D-LAN-02: o instalador provisiona o certificado chamando o exe com
    # `--gerar-certificado=<arquivo>`. O arquivo recebe o caminho do certificado
    # e o pin (SHA-256 do DER), sem segredos. Nenhum banco é acessado aqui.
    for argumento in sys.argv[1:]:
        if argumento.startswith("--gerar-certificado"):
            from app.core.tls_local import garantir_certificado

            certificado = garantir_certificado(diretorio=settings.tls_diretorio or None)
            conteudo = certificado.certfile + "\n" + certificado.pin + "\n"
            if "=" in argumento:
                Path(argumento.split("=", 1)[1]).write_text(conteudo, encoding="ascii")
            else:
                print(certificado.certfile)
                print(certificado.pin)
            return

    # Migração assistida Neon operacional → PostgreSQL embarcado (suporte):
    # cópia (COPY) do Neon + schema local + .env. Exige API parada e confirmação
    # explícita --confirmar-recriar (o banco local é recriado). A URL da
    # origem vem de PRINTGEST_NEON_URL_ORIGEM ou do .env vigente não-loopback
    # — nenhuma credencial viaja no instalador. Ver migracao_neon.py.
    if "--migrar-neon-para-local" in sys.argv[1:]:
        from app.core.migracao_neon import migrar_neon_para_local

        cnpj_argumento = next(
            (a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--cnpj=")),
            None,
        )
        caminho_env = (
            Path(sys.executable).resolve().parent / ".env"
            if getattr(sys, "frozen", False)
            else Path.cwd() / ".env"
        )
        try:
            resultado = migrar_neon_para_local(
                caminho_env=caminho_env,
                cnpj_explicito=cnpj_argumento,
                confirmar="--confirmar-recriar" in sys.argv[1:],
            )
        except Exception:
            logger.exception("Migração Neon → PostgreSQL embarcado FALHOU")
            raise SystemExit(1) from None
        logger.info("Migração Neon → PostgreSQL embarcado concluída: %s", resultado)
        print(resultado)
        return

    if settings.pg_embarcado:
        logger.info("Iniciando PostgreSQL embarcado...")
        from app.core.postgres_embarcado import garantir_postgres

        garantir_postgres()
    else:
        logger.info("Usando Neon Database (PostgreSQL gerenciado em nuvem)")

    # Verificar variáveis críticas
    logger.info(
        "DATABASE_URL configurada: %s", "SIM" if settings.database_url else "NAO"
    )
    logger.info("REDGEST_URL: %s", settings.redgest_url)
    logger.info("ENV: %s", settings.env)

    # O app herda o handler de arquivo instalado acima (sem stderr).
    from app.main import app

    logger.info(
        "Iniciando uvicorn na porta %s (host resolvido a seguir).",
        settings.api_port,
    )
    # `log_config=None`: não deixa o uvicorn substituir os handlers de arquivo
    # instalados por `_anexar_log_em_arquivo()` (nem apontá-los para o DEVNULL).
    #
    # No modo servidor (não estação), `0.0.0.0` permite que estações da rede
    # local se conectem — mas SÓ quando isso foi configurado explicitamente
    # (`PRINTGEST_API_HOST=0.0.0.0`). O padrão é `127.0.0.1` (fail-closed).
    # Modo estação: PRINTGEST_API_URL ou PRINTGEST_MODO_ESTACAO definido.
    modo_estacao = bool(
        os.environ.get("PRINTGEST_API_URL", "").strip()
        or os.environ.get("PRINTGEST_MODO_ESTACAO", "").strip().lower() in _LIGADO
    )
    host = resolver_host(settings.api_host, modo_estacao=modo_estacao)
    if modo_estacao:
        logger.warning(
            "AVISO: modo ESTAÇÃO detectado neste serviço (ambiente) — bind "
            "forçado em loopback (%s:%s); estações remotas NÃO conectarão. "
            "Confira PRINTGEST_API_URL/PRINTGEST_MODO_ESTACAO no .env ao "
            "lado do PrintGestAPI.exe.",
            host,
            settings.api_port,
        )
    if host == "0.0.0.0":
        logger.info(
            "Servidor ouvindo em todas as interfaces (0.0.0.0:%s) "
            "para aceitar estações na rede.",
            settings.api_port,
        )
    else:
        logger.info("Servidor ouvindo em %s:%s", host, settings.api_port)
    # D-LAN-02: em produção o transporte é HTTPS/TLS também na LAN. O default
    # é desligado para desenvolvimento/CI; o instalador do servidor liga.
    # 0.6.39: expor a API na rede SEM TLS é recusado (senha/Bearer em claro na
    # LAN). Loopback continua permitido sem TLS para desenvolvimento/CI.
    _loopback = host in {"127.0.0.1", "localhost", "::1"}
    if not _loopback and not settings.tls_habilitado:
        logger.critical(
            "RECUSADO: API exposta em %s:%s sem TLS (PRINTGEST_TLS desligado). "
            "Ligue o TLS ou use host loopback.",
            host,
            settings.api_port,
        )
        raise SystemExit(2)
    tls_kwargs: dict[str, str] = {}
    if settings.tls_habilitado:
        from app.core.tls_local import garantir_certificado

        certificado = garantir_certificado(diretorio=settings.tls_diretorio or None)
        tls_kwargs = {
            "ssl_certfile": certificado.certfile,
            "ssl_keyfile": certificado.keyfile,
        }
        logger.info(
            "TLS local habilitado na porta %s (pin do certificado: %s)",
            settings.api_port,
            certificado.pin,
        )
    uvicorn.run(
        app,
        host=host,
        port=settings.api_port,
        reload=False,
        log_config=None,
        **tls_kwargs,
    )


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    main()
