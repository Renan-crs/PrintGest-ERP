r"""Migração assistida Neon operacional → PostgreSQL embarcado (suporte).

Contexto: instalações antigas operavam direto no Neon (`public.usuario` lá
tem login + `senha_hash`), enquanto o Sync Agent só **envia** o outbox local
para o banco consolidado (`consolidado.evento_sync`, projeto separado) e o
PostgreSQL embarcado só nasce vazio (initdb + migrations + bootstrap). Não há
sincronização que desça usuários do Neon para o banco local — numa
reinstalação limpa o login do cliente por isso não é reconhecido.

Esta migração é **explícita e de suporte** (CLI do exe do servidor), nunca
automática no startup e nunca com credencial embutida no pacote:

    PrintGestAPI.exe --migrar-neon-para-local --confirmar-recriar --cnpj=<14>

1. Origem: `PRINTGEST_NEON_URL_ORIGEM` no ambiente do processo; sem ela, o
   `PRINTGEST_DATABASE_URL` vigente **se ainda apontar para fora do loopback**
   (instalação antiga preservada). Use a URL **direta** (sem `-pooler`) do
   Neon — `pg_dump` não roda sobre pooler.
2. Destino: PostgreSQL embarcado. Se a URL vigente já é loopback, ela é o
   destino; senão o destino canônico local do instalador.
3. Recusa se a porta da API estiver ocupada (daemon rodando): pare o
   PrintGest e o PrintGestAPI antes.
4. Antes de mexer: `pg_dump` do banco local atual (se existir) para
   `<raiz do postgres>\backups-migracao\` — é o rollback manual.
5. Recria o banco local, cria o schema pelas migrations (head do código) e
   copia as tabelas do Neon com `COPY` do psycopg (origem → destino, coluna a
   coluna na interseção). O `pg_dump` embarcado **não** serve aqui: ele é
   PostgreSQL 16 e o Neon operacional roda PG 18 — pg_dump antigo recusa
   servidor mais novo. Falha na cópia tenta voltar ao dump de (4).
6. Verifica empresa/CNPJ e contadores de usuários do tenant no destino e só
   então reescreve o `.env` (URL local, `PRINTGEST_PG_EMBARCADO=true` e o
   CNPJ). Sessões antigas (`usuario_sessao`) não são copiadas.

Limitação: o dump é do schema `public` inteiro (o Neon operacional é
compartilhado); o isolamento continua pelo CNPJ do tenant, como já era no
acesso direto ao Neon. A cópia é somente-leitura na origem.
"""

from __future__ import annotations

import logging
import os
import re
import socket
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg

from app.core import cnpj as cnpj_util
from app.core.config import settings
from app.core.postgres_embarcado import _partes_url, garantir_postgres, raiz_do_postgres

logger = logging.getLogger(__name__)

HOSTS_LOOPBACK = {"127.0.0.1", "localhost", "::1"}
URL_LOCAL_CANONICA = "postgresql+psycopg://printgest:printgest@127.0.0.1:5432/printgest"
_PADRAO_URL_NA_TEXTO = re.compile(r"postgresql(?:\+psycopg)?://[^\s'\"]+")


class MigracaoNeonError(RuntimeError):
    """Falha da migração assistida (mensagem segura: sem credencial)."""


# --------------------------------------------------------------------- URLs


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").strip().lower()


def _url_cli(url: str) -> str:
    """URL do driver → URL aceita pelas ferramentas pg_* (sem `+psycopg`)."""
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def _url_driver(url: str) -> str:
    if url.startswith("postgresql+psycopg://"):
        return url
    return url.replace("postgresql://", "postgresql+psycopg://", 1)


def _com_ssl(url: str) -> str:
    """Neon exige TLS: acrescenta `sslmode=require` fora do loopback."""
    partes = urlsplit(url)
    if (partes.hostname or "").lower() in HOSTS_LOOPBACK:
        return url
    if "sslmode=" in (partes.query or ""):
        return url
    query = f"{partes.query}&sslmode=require" if partes.query else "sslmode=require"
    return urlunsplit(partes._replace(query=query))


def resolver_origem(explicita: str | None = None) -> str:
    """URL do Neon operacional: ambiente explícito ou a vigente não-loopback."""
    candidata = (
        (explicita or "").strip()
        or (os.environ.get("PRINTGEST_NEON_URL_ORIGEM") or "").strip()
        or (settings.database_url or "").strip()
    )
    partes = urlsplit(candidata)
    if partes.scheme.split("+")[0] != "postgresql" or not partes.hostname:
        raise MigracaoNeonError(
            "Origem inválida: informe PRINTGEST_NEON_URL_ORIGEM com a URL "
            "direta (sem -pooler) do Neon operacional."
        )
    if (partes.hostname or "").lower() in HOSTS_LOOPBACK:
        raise MigracaoNeonError(
            "A origem aponta para loopback (o próprio banco local) — a "
            "migração precisa da URL do Neon operacional fora desta máquina."
        )
    return _com_ssl(_url_cli(candidata))


def resolver_destino() -> str:
    """URL (forma driver) do PG embarcado: vigente se loopback, senão canônica."""
    atual = (settings.database_url or "").strip()
    if atual and _host(atual) in HOSTS_LOOPBACK:
        return _url_driver(atual)
    return URL_LOCAL_CANONICA


def resolver_cnpj(explicito: str | None = None) -> str:
    """CNPJ do tenant: argumento → `.env` → cofre local (ordem do backend)."""
    candidato = (explicito or "").strip() or (settings.empresa_cnpj or "").strip()
    if not candidato:
        try:
            from app.services import tenants

            candidato = tenants.cnpj_do_tenant()
        except Exception:  # noqa: BLE001 - cofre ilegível não impede a migração
            candidato = ""
    return cnpj_util.normalizar(candidato)


def _url_com_banco(url_cli: str, banco: str) -> str:
    return urlunsplit(urlsplit(url_cli)._replace(path=f"/{banco}"))


def _url_sem_senha(url_cli: str) -> str:
    """Mesma URL sem a senha — subprocessos recebem a senha por PGPASSWORD."""
    partes = urlsplit(url_cli)
    host = partes.hostname or ""
    netloc = host
    if partes.port:
        netloc = f"{host}:{partes.port}"
    if partes.username:
        netloc = f"{partes.username}@{netloc}"
    return urlunsplit(partes._replace(netloc=netloc))


def _env_com_senhas(segredos: tuple[str, ...]) -> dict[str, str]:
    ambiente = dict(os.environ)
    for segredo in segredos:
        senha = urlsplit(segredo).password
        if senha:
            ambiente["PGPASSWORD"] = senha
    return ambiente


def _ident(nome: str) -> str:
    return '"' + nome.replace('"', '""') + '"'


def _mascarar(texto: str, *segredos: str) -> str:
    resultado = texto
    for segredo in segredos:
        if segredo:
            resultado = resultado.replace(segredo, "***")
            senha = urlsplit(segredo).password
            if senha:
                resultado = resultado.replace(senha, "***")
    return _PADRAO_URL_NA_TEXTO.sub("postgresql://***", resultado)


# ------------------------------------------------------------------ comandos


def _bin_dir() -> Path:
    pasta = raiz_do_postgres() / "pgsql" / "bin"
    faltando = [
        nome
        for nome in ("pg_dump.exe", "pg_restore.exe", "psql.exe")
        if not (pasta / nome).exists()
    ]
    if faltando:
        raise MigracaoNeonError(
            f"Ferramenta(s) do PostgreSQL embarcado ausente(s) em {pasta}: "
            + ", ".join(faltando)
            + ". Reinstale o PrintGest ERP."
        )
    return pasta


def _porta_api_em_uso() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", settings.api_port), timeout=0.5):
            return True
    except OSError:
        return False


def _executar(
    etapa: str, comando: list[str | Path], *, segredos: tuple[str, ...] = ()
) -> str:
    resultado = subprocess.run(
        [str(c) for c in comando],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=900,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        env=_env_com_senhas(segredos),
    )
    if resultado.returncode != 0:
        detalhe = _mascarar((resultado.stderr or "")[-1500:], *segredos)
        raise MigracaoNeonError(
            f"Falha na etapa '{etapa}' (pg saiu com código "
            f"{resultado.returncode}): {detalhe.strip() or 'sem detalhe'}"
        )
    return resultado.stdout or ""


def _psql(
    bin_dir: Path, url_manutencao: str, sql: str, segredos: tuple[str, ...]
) -> str:
    return _executar(
        f"psql ({sql.split()[0].lower()})",
        [
            bin_dir / "psql.exe",
            "-v",
            "ON_ERROR_STOP=1",
            "-d",
            _url_sem_senha(url_manutencao),
            "-tAc",
            sql,
        ],
        segredos=segredos,
    )


def _recriar_banco(
    bin_dir: Path,
    url_manutencao: str,
    banco: str,
    usuario: str,
    segredos: tuple[str, ...],
) -> None:
    _psql(
        bin_dir,
        url_manutencao,
        f"DROP DATABASE IF EXISTS {_ident(banco)} WITH (FORCE)",
        segredos,
    )
    _psql(
        bin_dir,
        url_manutencao,
        f"CREATE DATABASE {_ident(banco)} OWNER {_ident(usuario)}",
        segredos,
    )


def _escalar(cur) -> int:
    linha = cur.fetchone()
    return int(linha[0]) if linha else 0


def _verificar_destino(url_cli: str, cnpj: str, *, conexao=None) -> dict:
    """Confere empresa/usuários do tenant no destino (nunca devolve hash)."""
    dono = conexao is None
    conn = conexao or psycopg.connect(url_cli, connect_timeout=10)
    try:
        with conn.cursor() as cur:
            if cnpj:
                cur.execute("SELECT id FROM empresa WHERE cnpj = %s", (cnpj,))
                linha = cur.fetchone()
                if not linha:
                    return {
                        "empresa_localizada": False,
                        "filiais": 0,
                        "usuarios": 0,
                        "usuarios_com_senha": 0,
                    }
                empresa_id = linha[0]
                cur.execute(
                    "SELECT id FROM filial WHERE empresa_id = %s", (empresa_id,)
                )
                filiais = [r[0] for r in cur.fetchall()]
                cur.execute(
                    "SELECT count(*) FROM usuario WHERE filial_id = ANY(%s)",
                    (filiais,),
                )
                total = _escalar(cur)
                cur.execute(
                    "SELECT count(*) FROM usuario WHERE filial_id = ANY(%s) "
                    "AND senha_hash IS NOT NULL",
                    (filiais,),
                )
                com_senha = _escalar(cur)
                return {
                    "empresa_localizada": True,
                    "filiais": len(filiais),
                    "usuarios": total,
                    "usuarios_com_senha": com_senha,
                }
            cur.execute("SELECT count(*) FROM empresa")
            empresas = _escalar(cur)
            cur.execute("SELECT count(*) FROM usuario")
            return {
                "empresa_localizada": empresas > 0,
                "empresas": empresas,
                "usuarios": _escalar(cur),
                "usuarios_com_senha": None,
            }
    finally:
        if dono:
            conn.close()


# ----------------------------------------------------------------------- .env


def _url_nominal_destino(destino_driver: str) -> str:
    """URL local nominal para o `.env`: o daemon resolve a senha SCRAM real
    do cofre em memória a cada subida — a senha efetiva nunca vai ao arquivo
    (antes, esta migração gravava a senha aleatória em claro e, via arquivo
    temporário + replace, ainda derrubava a ACL restrita do instalador)."""
    _, porta, usuario, banco = _partes_url(destino_driver)
    host = urlsplit(destino_driver).hostname or "127.0.0.1"
    return f"{urlsplit(destino_driver).scheme}://{usuario}:{usuario}@{host}:{porta}/{banco}"


def atualizar_env(caminho_env: Path, url_driver_destino: str, cnpj: str) -> None:
    """Reescreve as chaves da migração NO MESMO arquivo (preserva a ACL).

    Escrever truncando o inode existente mantém as permissões restritas que
    o instalador aplicou; arquivo temporário + `os.replace` trocaria o
    arquivo e herdaria a ACL larga do diretório. A linha da origem
    (`PRINTGEST_NEON_URL_ORIGEM`) é removida: migração concluída, ela não
    deve persistir na instalação.
    """
    substituicoes = {
        "PRINTGEST_DATABASE_URL": url_driver_destino,
        "PRINTGEST_PG_EMBARCADO": "true",
    }
    if cnpj:
        substituicoes["PRINTGEST_EMPRESA_CNPJ"] = cnpj
    linhas = (
        caminho_env.read_text(encoding="utf-8-sig").splitlines()
        if caminho_env.exists()
        else []
    )
    vistas: set[str] = set()
    saida: list[str] = []
    for linha in linhas:
        chave = linha.split("=", 1)[0].strip() if "=" in linha else ""
        if chave == "PRINTGEST_NEON_URL_ORIGEM":
            continue
        if chave in substituicoes:
            saida.append(f"{chave}={substituicoes[chave]}")
            vistas.add(chave)
        else:
            saida.append(linha)
    for chave, valor in substituicoes.items():
        if chave not in vistas:
            saida.append(f"{chave}={valor}")
    conteudo = "\n".join(saida) + "\n"
    if caminho_env.exists():
        with caminho_env.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(conteudo)
    else:
        caminho_env.write_text(conteudo, encoding="utf-8")


def _aplicar_migrations_destino(destino_driver: str) -> None:
    """`alembic upgrade head` contra o DESTINO (a vigente pode ser o Neon)."""
    from app.core.migrations import aplicar_migrations

    anterior = settings.database_url
    settings.database_url = destino_driver
    try:
        aplicar_migrations()
    finally:
        settings.database_url = anterior


def _copiar_neon_para_local(
    origem_cli: str,
    destino_cli: str,
    *,
    origem_conn=None,
    destino_conn=None,
) -> dict:
    """COPY tabela a tabela Neon → PG embarcado (independente da versão).

    O destino já tem o schema (migrations). Copia a interseção de colunas
    não-geradas das tabelas `public` comuns aos dois lados, exceto
    `alembic_version` (o destino já está no head) e `usuario_sessao` (sessão
    antiga não migra; o usuário refaz login). `session_replication_role=
    replica` no destino dispensa ordem topológica de FK/triggers durante a
    carga; ao fim, as sequências voltam ao máximo copiado.
    """
    excluir = {"alembic_version", "usuario_sessao"}
    src_dono = origem_conn is None
    dst_dono = destino_conn is None
    src = origem_conn or psycopg.connect(origem_cli, connect_timeout=15)
    dst = destino_conn or psycopg.connect(destino_cli, connect_timeout=15)
    tabelas_copiadas: list[str] = []
    linhas = 0
    try:
        with dst.cursor() as cur:
            cur.execute(
                "SELECT set_config('session_replication_role', 'replica', true)"
            )
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' "
                "ORDER BY table_name"
            )
            tabelas_destino = [r[0] for r in cur.fetchall() if r[0] not in excluir]
            cur.execute(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND is_generated = 'NEVER' "
                "ORDER BY table_name, ordinal_position"
            )
            colunas_destino: dict[str, list[str]] = {}
            for tabela, coluna in cur.fetchall():
                colunas_destino.setdefault(tabela, []).append(coluna)
            cur.execute(
                "SELECT tc.table_name, kcu.column_name "
                "FROM information_schema.table_constraints tc "
                "JOIN information_schema.key_column_usage kcu "
                "ON kcu.constraint_name = tc.constraint_name "
                "AND kcu.constraint_schema = tc.constraint_schema "
                "WHERE tc.constraint_type = 'PRIMARY KEY' "
                "AND tc.table_schema = 'public' "
                "ORDER BY tc.table_name, kcu.ordinal_position"
            )
            pk_por_tabela: dict[str, str] = {}
            for tabela, coluna in cur.fetchall():
                pk_por_tabela.setdefault(tabela, coluna)

        with src.cursor() as cur:
            cur.execute(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' ORDER BY table_name, ordinal_position"
            )
            colunas_origem: dict[str, list[str]] = {}
            for tabela, coluna in cur.fetchall():
                colunas_origem.setdefault(tabela, []).append(coluna)

        for tabela in tabelas_destino:
            if tabela not in colunas_origem:
                continue
            colunas = [
                c
                for c in colunas_destino.get(tabela, [])
                if c in colunas_origem[tabela]
            ]
            if not colunas:
                continue
            lista = ", ".join(_ident(c) for c in colunas)
            with (
                src.cursor() as scur,
                scur.copy(
                    f"COPY (SELECT {lista} FROM {_ident(tabela)}) TO STDOUT"
                ) as saida,
                dst.cursor() as dcur,
                dcur.copy(f"COPY {_ident(tabela)} ({lista}) FROM STDIN") as entrada,
            ):
                while pedaco := saida.read():
                    entrada.write(pedaco)
            with dst.cursor() as dcur:
                dcur.execute(f"SELECT count(*) FROM {_ident(tabela)}")
                linhas += _escalar(dcur)
            tabelas_copiadas.append(tabela)

        for tabela in tabelas_copiadas:
            pk = pk_por_tabela.get(tabela)
            if not pk:
                continue
            with dst.cursor() as cur:
                cur.execute(
                    "SELECT pg_get_serial_sequence(%s, %s)", (f"public.{tabela}", pk)
                )
                linha = cur.fetchone()
                if linha and linha[0]:
                    cur.execute(
                        f"SELECT setval(%s, COALESCE((SELECT MAX({_ident(pk)}) "
                        f"FROM {_ident(tabela)}), 1))",
                        (linha[0],),
                    )
        if dst_dono:
            dst.commit()
    except Exception as exc:  # qualquer cópia parcial aborta e volta atrás
        if dst_dono:
            dst.rollback()
        detalhe = _mascarar(str(exc), origem_cli, destino_cli)
        raise MigracaoNeonError(
            f"Falha ao copiar os dados do Neon: {type(exc).__name__}: {detalhe}"
        ) from exc
    finally:
        if src_dono:
            src.close()
        if dst_dono:
            dst.close()
    return {"tabelas": len(tabelas_copiadas), "linhas": linhas}


# ------------------------------------------------------------------- migração


def migrar_neon_para_local(
    *,
    caminho_env: Path,
    cnpj_explicito: str | None = None,
    confirmar: bool = False,
    origem_explicita: str | None = None,
    conexao_verificacao=None,
) -> dict:
    """Cópia do Neon (public) → recriação do PG embarcado → `.env` local.

    Exige `confirmar=True` (o banco local atual é recriado) e a API parada.
    Devolve o resumo (contadores, caminho do dump de segurança, sem segredo).
    """
    if not confirmar:
        raise MigracaoNeonError(
            "Migração cancelada: ela recria o banco local. Passe "
            "--confirmar-recriar explícito (com a API parada) para continuar."
        )
    origem_cli = resolver_origem(origem_explicita)
    destino_driver = resolver_destino()
    destino_cli = _url_cli(destino_driver)
    segredos = (origem_cli, destino_cli)
    cnpj = resolver_cnpj(cnpj_explicito)

    _, _, usuario_destino, banco_destino = _partes_url(destino_driver)

    if _porta_api_em_uso():
        raise MigracaoNeonError(
            f"A porta {settings.api_port} está em uso (daemon rodando). "
            "Feche o PrintGest/PrintGestAPI e execute a migração de novo."
        )
    bin_dir = _bin_dir()
    # O cluster pode trocar a senha nominal pela SCRAM da instalação; a URL
    # efetiva devolvida é a que autentica nas etapas seguintes.
    retorno = garantir_postgres(destino_driver)
    if isinstance(retorno, str) and retorno:
        destino_driver = retorno
        destino_cli = _url_cli(destino_driver)
        segredos = (origem_cli, destino_cli)

    url_manutencao = _url_com_banco(destino_cli, "postgres")
    existe = (
        _psql(
            bin_dir,
            url_manutencao,
            "SELECT 1 FROM pg_database WHERE datname = "
            f"'{banco_destino.replace(chr(39), chr(39) * 2)}'",
            segredos,
        ).strip()
        == "1"
    )

    pasta_seguranca = raiz_do_postgres() / "backups-migracao"
    pasta_seguranca.mkdir(parents=True, exist_ok=True)
    carimbo = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    copia_seguranca: Path | None = None
    if existe:
        copia_seguranca = pasta_seguranca / f"pre-migracao-neon_{carimbo}.dump"
        _executar(
            "dump de segurança do banco local atual",
            [
                bin_dir / "pg_dump.exe",
                "-Fc",
                "--no-owner",
                "--no-privileges",
                "--schema=public",
                "-f",
                copia_seguranca,
                _url_sem_senha(destino_cli),
            ],
            segredos=segredos,
        )

    logger.info(
        "Migração Neon→local: recriando o banco '%s' e copiando os dados.",
        banco_destino,
    )
    _recriar_banco(bin_dir, url_manutencao, banco_destino, usuario_destino, segredos)
    try:
        _aplicar_migrations_destino(destino_driver)
        copia = _copiar_neon_para_local(origem_cli, destino_cli)
    except Exception as exc:
        if copia_seguranca is not None and copia_seguranca.exists():
            logger.warning(
                "A cópia do Neon falhou; voltando ao dump de segurança %s.",
                copia_seguranca,
            )
            try:
                _recriar_banco(
                    bin_dir,
                    url_manutencao,
                    banco_destino,
                    usuario_destino,
                    segredos,
                )
                _executar(
                    "rollback para o dump de segurança local",
                    [
                        bin_dir / "pg_restore.exe",
                        "--no-owner",
                        "--no-privileges",
                        "--exit-on-error",
                        "-d",
                        _url_sem_senha(destino_cli),
                        copia_seguranca,
                    ],
                    segredos=segredos,
                )
            except Exception as rollback_exc:  # noqa: BLE001 - reporta os dois
                raise MigracaoNeonError(
                    "A cópia do Neon falhou E o rollback também: "
                    f"{exc} | rollback: {rollback_exc} | dump de "
                    f"segurança preservado em {copia_seguranca}"
                ) from exc
            raise MigracaoNeonError(
                "A cópia do Neon falhou; o banco local anterior foi "
                f"restaurado do dump de segurança {copia_seguranca}. "
                f"Detalhe: {exc}"
            ) from exc
        raise
    logger.info(
        "Migração Neon→local: %s tabelas e %s linhas copiadas.",
        copia["tabelas"],
        copia["linhas"],
    )

    verificacao = _verificar_destino(destino_cli, cnpj, conexao=conexao_verificacao)
    if cnpj and not verificacao["empresa_localizada"]:
        raise MigracaoNeonError(
            f"Cópia concluída, mas a empresa do CNPJ {cnpj} não foi "
            "localizada no destino (a origem não contém esse tenant?). "
            "O .env NÃO foi alterado; confira o CNPJ e tente de novo. "
            + (
                f"Dump de segurança do banco anterior: {copia_seguranca}"
                if copia_seguranca
                else ""
            )
        )

    atualizar_env(Path(caminho_env), _url_nominal_destino(destino_driver), cnpj)
    resultado = {
        "ok": True,
        "cnpj": cnpj or None,
        "banco_destino": banco_destino,
        "dump_seguranca_local": str(copia_seguranca) if copia_seguranca else None,
        "copia": copia,
        "verificacao": verificacao,
        "env_atualizado": str(caminho_env),
    }
    logger.info(
        "Migração Neon→PG local concluída: tenant=%s usuarios=%s com_senha=%s.",
        resultado["cnpj"],
        verificacao.get("usuarios"),
        verificacao.get("usuarios_com_senha"),
    )
    return resultado
