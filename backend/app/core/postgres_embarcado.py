r"""PostgreSQL embarcado: prepara o cluster no primeiro uso da instalação.

O instalador entrega os binários do PostgreSQL em `<raiz>\pgsql` e este módulo
deixa o banco pronto para o Local API Service — o usuário final não configura
nada de banco (PRD §5: instalação única, sem configuração manual). A sequência
é idempotente e roda no início do `run_server.py` (exe congelado):

1. `initdb` quando `<raiz>\data` não tem `PG_VERSION` — locale C, UTF8,
   autenticação SCRAM-SHA-256 com senha aleatória por instalação (guardada
   no cofre DPAPI local, `cofre_postgres`), escuta só em 127.0.0.1. Clusters
   legados em `trust` são fechados na primeira subida (ALTER ROLE + pg_hba).
2. `pg_ctl start` se o cluster não estiver no ar (porta e endereço vindos do
   `database_url`; log em `<raiz>\postgres.log`).
3. Espera `pg_isready` aceitar conexões (subida a frio pode levar segundos).
4. `CREATE DATABASE` do banco da URL quando ainda não existir.

Ativado por `PRINTGEST_PG_EMBARCADO=true` (o `.env` gerado pelo instalador
carrega a chave); em desenvolvimento o flag fica desligado e nada roda.
"""

from __future__ import annotations

import logging
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit, urlunsplit

from app.core.config import settings

logger = logging.getLogger("printgest")

TEMPO_LIMITE_SUBIDA_SEGUNDOS = 60
_NOME_BANCO_VALIDO = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _partes_url(url: str | None = None) -> tuple[str, int, str, str]:
    """(host, porta, usuário, banco) do `database_url` — fonte única da verdade.

    O cluster embarcado atende apenas a interface de loopback; uma URL
    apontando para outro host é erro de configuração, não algo para "corrigir".
    """
    u = urlsplit(url or settings.database_url)
    if u.scheme.split("+")[0] != "postgresql":
        raise RuntimeError(
            "PRINTGEST_DATABASE_URL inesperado para o PostgreSQL embarcado: "
            f"scheme={u.scheme!r} (sem credenciais)."
        )
    host = u.hostname or ""
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError(
            "O PostgreSQL embarcado só atende 127.0.0.1 — ajuste o "
            "PRINTGEST_DATABASE_URL da instalação."
        )
    usuario = unquote(u.username or "printgest")
    banco = (u.path or "").lstrip("/") or "printgest"
    if not _NOME_BANCO_VALIDO.match(banco):
        raise RuntimeError(
            f"Nome de banco inválido no PRINTGEST_DATABASE_URL: {banco!r}"
        )
    return host, u.port or 5432, usuario, banco


def raiz_do_postgres() -> Path:
    """Onde vivem `pgsql\bin` e `data` do PostgreSQL embarcado."""
    if settings.pg_raiz.strip():
        return Path(settings.pg_raiz.strip())
    if getattr(sys, "frozen", False):
        # Layout do instalador: {app}\PrintGestAPI\PrintGestAPI.exe e
        # {app}\postgres\pgsql\bin — a raiz é IRMÃ da pasta do executável
        # (não a pasta do exe, e nem o cwd do atalho).
        return Path(sys.executable).resolve().parent.parent / "postgres"
    return Path(__file__).resolve().parents[3] / ".dev" / "postgres"


def _rodar(comando: list[str], etapa: str, *, env: dict[str, str] | None = None) -> str:
    """Executa uma ferramenta do PostgreSQL; devolve a saída ou explode alto."""
    resultado = subprocess.run(
        [str(c) for c in comando],
        capture_output=True,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
        env=env,
    )
    if resultado.returncode != 0:
        detalhe = (resultado.stdout or "") + (resultado.stderr or "")
        raise RuntimeError(
            f"Falha ao preparar o banco local ({etapa}).\n{detalhe.strip()[-2000:]}"
        )
    return resultado.stdout or ""


def _no_ar(bin_dir: Path, data_dir: Path) -> bool:
    resultado = subprocess.run(
        [str(bin_dir / "pg_ctl.exe"), "status", "-D", str(data_dir)],
        capture_output=True,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )
    return resultado.returncode == 0


def _inicializar(bin_dir: Path, data_dir: Path, usuario: str, pwfile: Path) -> None:
    logger.info("Primeira execução: inicializando o banco local (initdb)...")
    _rodar(
        [
            bin_dir / "initdb.exe",
            "-D",
            data_dir,
            "-U",
            usuario,
            "--locale=C",
            "--encoding=UTF8",
            "-A",
            "scram-sha-256",
            f"--pwfile={pwfile}",
        ],
        "initdb",
    )


def _iniciar(bin_dir: Path, data_dir: Path, log: Path, host: str, porta: int) -> None:
    logger.info("Iniciando o PostgreSQL embarcado em %s:%s...", host, porta)
    # NÃO capturar a saída do `pg_ctl start`: o postgres.exe (processo NETO,
    # destacado) herda os handles de stdout/stderr do pg_ctl — com pipe, o
    # `subprocess.run` espera o EOF do pipe que o postgres mantém aberto e
    # trava para sempre (doc do pg_ctl: use `-l` para o log). O diagnóstico
    # de erro vem do retorno e do `postgres.log` apontado por `-l`.
    comando = [
        str(bin_dir / "pg_ctl.exe"),
        "start",
        "-D",
        str(data_dir),
        "-l",
        str(log),
        "-o",
        f"-p {porta} -c listen_addresses={host}",
    ]
    resultado = subprocess.run(
        comando,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )
    if resultado.returncode != 0:
        cauda = ""
        try:
            cauda = log.read_text(encoding="utf-8", errors="replace")[-2000:]
        except OSError:
            pass
        raise RuntimeError(
            f"Falha ao preparar o banco local (pg_ctl start).\n{cauda.strip()}"
        )


def _aguardar(bin_dir: Path, host: str, porta: int) -> None:
    pronto = False
    for _ in range(TEMPO_LIMITE_SUBIDA_SEGUNDOS * 2):
        resultado = subprocess.run(
            [
                str(bin_dir / "pg_isready.exe"),
                "-h",
                host,
                "-p",
                str(porta),
                "-q",
            ],
            capture_output=True,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
        if resultado.returncode == 0:
            pronto = True
            break
        time.sleep(0.5)
    if not pronto:
        raise RuntimeError(
            f"O banco local não respondeu em {host}:{porta} em até "
            f"{TEMPO_LIMITE_SUBIDA_SEGUNDOS} s."
        )


def _garantir_banco(
    bin_dir: Path, host: str, porta: int, usuario: str, banco: str, senha: str = ""
) -> None:
    psql = bin_dir / "psql.exe"
    env = {**os.environ, "PGPASSWORD": senha} if senha else None
    existe = _rodar(
        [
            psql,
            "-h",
            host,
            "-p",
            str(porta),
            "-d",
            "postgres",
            "-U",
            usuario,
            "-tAc",
            f"SELECT 1 FROM pg_database WHERE datname = '{banco}'",
        ],
        "psql",
        env=env,
    ).strip()
    if existe != "1":
        logger.info("Criando o banco de dados '%s'...", banco)
        _rodar(
            [
                psql,
                "-h",
                host,
                "-p",
                str(porta),
                "-d",
                "postgres",
                "-U",
                usuario,
                "-c",
                f'CREATE DATABASE "{banco}" OWNER "{usuario}"',
            ],
            "CREATE DATABASE",
            env=env,
        )


def _senha_salva() -> str:
    from app.core import cofre_postgres

    return cofre_postgres.ler()


def _salvar_senha(senha: str) -> None:
    from app.core import cofre_postgres

    cofre_postgres.guardar(senha)


def _gerar_senha() -> str:
    return secrets.token_urlsafe(24)


def _ident(nome: str) -> str:
    return '"' + nome.replace('"', '""') + '"'


def _url_com_senha(url: str, senha: str) -> str:
    """URL loopback com a senha efetiva (forma driver preservada)."""
    partes = urlsplit(url)
    usuario = quote(unquote(partes.username or "printgest"), safe="")
    host = partes.hostname or "127.0.0.1"
    netloc = f"{usuario}:{quote(senha, safe='')}@{host}"
    if partes.port:
        netloc += f":{partes.port}"
    return urlunsplit(partes._replace(netloc=netloc))


def _aplicar_senha_efetiva(url_base: str, senha: str) -> str:
    """Aponta `settings`/ambiente para a senha real e devolve a URL efetiva.

    Roda antes da criação do engine (`app.db` só é importado depois, no
    `run_server`), então o pool já nasce com a credencial SCRAM certa.
    """
    efetiva = _url_com_senha(url_base, senha)
    settings.database_url = efetiva
    os.environ["PRINTGEST_DATABASE_URL"] = efetiva
    return efetiva


def _hba_usa_trust(data_dir: Path) -> bool:
    hba = data_dir / "pg_hba.conf"
    if not hba.exists():
        return False
    for linha in hba.read_text(encoding="utf-8", errors="replace").splitlines():
        texto = linha.split("#", 1)[0].strip()
        if texto and texto.split()[-1] == "trust":
            return True
    return False


def _fechar_cluster_trust(
    bin_dir: Path,
    data_dir: Path,
    host: str,
    porta: int,
    usuario: str,
    senha_nova: str,
) -> None:
    """Cluster pré-P0 (trust): define a senha SCRAM e fecha o pg_hba.

    A conexão do `ALTER ROLE` ainda entra pelo trust vigente; depois o
    pg_hba é reescrito e recarregado. Chamador garante o servidor no ar.
    """
    literal = "'" + senha_nova.replace("'", "''") + "'"
    _rodar(
        [
            bin_dir / "psql.exe",
            "-h",
            host,
            "-p",
            str(porta),
            "-d",
            "postgres",
            "-U",
            usuario,
            "-v",
            "ON_ERROR_STOP=1",
            "-tAc",
            f"ALTER ROLE {_ident(usuario)} PASSWORD {literal}",
        ],
        "ALTER ROLE (fechar trust)",
    )
    hba = data_dir / "pg_hba.conf"
    linhas: list[str] = []
    for linha in hba.read_text(encoding="utf-8", errors="replace").splitlines():
        texto = linha.split("#", 1)[0]
        linhas.append(
            re.sub(r"\btrust\b", "scram-sha-256", texto) + linha[len(texto) :]
        )
    hba.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    _rodar(
        [bin_dir / "pg_ctl.exe", "reload", "-D", data_dir],
        "pg_ctl reload",
    )
    logger.info("PostgreSQL local fechado com SCRAM (cluster legado migrado).")


def _testar_senha(
    bin_dir: Path, host: str, porta: int, usuario: str, senha: str
) -> bool:
    """True se `senha` autentica no cluster (SELECT 1 de prova, sem vazar)."""
    resultado = subprocess.run(
        [
            str(bin_dir / "psql.exe"),
            "-h",
            host,
            "-p",
            str(porta),
            "-d",
            "postgres",
            "-U",
            usuario,
            "-v",
            "ON_ERROR_STOP=1",
            "-tAc",
            "SELECT 1",
        ],
        capture_output=True,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
        env={**os.environ, "PGPASSWORD": senha},
    )
    return resultado.returncode == 0


def garantir_postgres(url: str | None = None) -> str:
    """Deixa o PostgreSQL embarcado no ar com o banco da URL criado.

    `url` permite preparar o cluster para um destino loopback específico
    (migração Neon→local, onde a URL vigente ainda aponta para a origem).
    Devolve a URL efetiva (com a senha SCRAM por instalação já aplicada em
    `settings`/ambiente). A senha fica no cofre DPAPI local — nunca no
    template nem derivada de valor público.
    """
    raiz = raiz_do_postgres()
    bin_dir = raiz / "pgsql" / "bin"
    if not (bin_dir / "pg_ctl.exe").exists():
        raise RuntimeError(
            f"PostgreSQL embarcado não encontrado em {bin_dir}. "
            "Reinstale o PrintGest ERP."
        )
    data_dir = raiz / "data"
    log = raiz / "postgres.log"
    url_base = url or settings.database_url
    host, porta, usuario, banco = _partes_url(url_base)

    senha = _senha_salva()
    cluster_existe = (data_dir / "PG_VERSION").exists()
    if not cluster_existe:
        if not senha:
            senha = _gerar_senha()
            _salvar_senha(senha)
        fd, nome_tmp = tempfile.mkstemp(prefix="printgest-pw-", dir=str(raiz))
        pwfile = Path(nome_tmp)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(senha + "\n")
            _inicializar(bin_dir, data_dir, usuario, pwfile)
        finally:
            pwfile.unlink(missing_ok=True)
    if not _no_ar(bin_dir, data_dir):
        _iniciar(bin_dir, data_dir, log, host, porta)
    _aguardar(bin_dir, host, porta)
    if cluster_existe and _hba_usa_trust(data_dir):
        if not senha:
            senha = _gerar_senha()
            _salvar_senha(senha)
        _fechar_cluster_trust(bin_dir, data_dir, host, porta, usuario, senha)
    if not senha:
        # Cluster SCRAM sem cofre legível: a senha da URL é a única pista —
        # mas só persiste DEPOIS de provar que ela autentica. Salvar a senha
        # nominal do template sem testar travava o boot para sempre (o
        # fallback era pulado nas subidas seguintes com a senha errada salva).
        candidata = unquote(urlsplit(url_base).password or "")
        if candidata and _testar_senha(bin_dir, host, porta, usuario, candidata):
            senha = candidata
            _salvar_senha(senha)
    if not senha:
        raise RuntimeError(
            "A senha do PostgreSQL local não foi encontrada no cofre desta "
            "máquina. Restaure o arquivo postgres.dat do cofre ou peça ao "
            "suporte para redefinir a senha do cluster."
        )
    url_efetiva = _aplicar_senha_efetiva(url_base, senha)
    _garantir_banco(bin_dir, host, porta, usuario, banco, senha)
    logger.info("PostgreSQL embarcado pronto em %s:%s/%s.", host, porta, banco)
    return url_efetiva
