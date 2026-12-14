"""Backup local e espelho no Neon (PRD v3.3 §3.3/§3.4/§3.7).

REGRAS DE SEGURANÇA:
- pg_dump/pg_restore são chamados com **lista de argumentos** (nunca shell=True).
- O destino é validado como diretório existente; nunca apagamos dados do cliente.
- O envio ao Neon só ocorre com `termo_backup.aceito = true` (RF-LG-01).
- O dump local continua disponível em QUALQUER estado de licença (RF-BK-05).
- Nenhuma credencial é gravada em arquivo de texto: a URL do Neon fica no
  cofre de integrações (`cofre_integracoes`) quando usarmos o espelho.

NOTA: a restauração efetiva em máquina limpa exige a ferramenta `pg_restore`
disponível no servidor. Aqui expomos o comando seguro e registramos o resultado.
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.postgres_embarcado import raiz_do_postgres
from app.models.plataforma import BackupConfig, TermoBackup
from app.services import tenants

_TERMO_VERSAO = "1.0"


def _config(db: Session, filial_id: int, criar: bool = True) -> BackupConfig | None:
    cfg = (
        db.query(BackupConfig)
        .filter(tenants.criterio_filial(db, BackupConfig.filial_id, filial_id))
        .first()
    )
    if cfg is None and criar:
        cfg = BackupConfig(
            filial_id=tenants.filial_de_gravacao(db, filial_id),
            horario="02:00",
            retencao_dias=14,
        )
        db.add(cfg)
        db.flush()
    return cfg


def obter(db: Session, *, filial_id: int) -> dict:
    # Leitura pura: NÃO cria a config (a semente é da escrita `configurar`).
    # Criar no GET levantaria 409 num inquilino sem matriz — um GET não pode
    # falhar por causa de um cadastro de escrita ausente.
    cfg = _config(db, filial_id, criar=False)
    if cfg is None:
        return {}
    return {
        "id": cfg.id,
        "filial_id": cfg.filial_id,
        "horario": cfg.horario,
        "retencao_dias": cfg.retencao_dias,
        "destino": cfg.destino,
        "neon_espelho": bool(cfg.neon_espelho),
        "ultimo_backup_em": cfg.ultimo_backup_em,
        "ultimo_backup_ok": cfg.ultimo_backup_ok,
        "ultimo_backup_tamanho": cfg.ultimo_backup_tamanho,
        "ultimo_envio_neon_em": cfg.ultimo_envio_neon_em,
        "ultimo_envio_neon_ok": cfg.ultimo_envio_neon_ok,
    }


def configurar(db: Session, *, filial_id: int, dados: dict) -> dict:
    cfg = _config(db, filial_id)
    assert cfg is not None  # criar=True
    horario = dados.get("horario")
    if horario:
        try:
            horas, minutos = horario.split(":")
            if not (0 <= int(horas) <= 23 and 0 <= int(minutos) <= 59):
                raise ValueError
        except (ValueError, TypeError):
            raise HTTPException(400, "horario deve estar no formato HH:MM.")
    destino = dados.get("destino")
    if destino and not Path(destino).is_dir():
        raise HTTPException(400, "O diretório de destino não existe.")
    for chave in ("horario", "retencao_dias", "destino", "neon_espelho"):
        if chave in dados and dados[chave] is not None:
            setattr(cfg, chave, dados[chave])
    cfg.atualizado_em = datetime.now(UTC)
    db.commit()
    db.refresh(cfg)
    return obter(db, filial_id=filial_id)


def termo(db: Session, *, filial_id: int) -> dict:
    atual = (
        db.query(TermoBackup)
        .filter(tenants.criterio_filial(db, TermoBackup.filial_id, filial_id))
        .order_by(TermoBackup.aceito_em.desc(), TermoBackup.id.desc())
        .first()
    )
    if atual is None:
        return {"aceito": False, "versao": _TERMO_VERSAO}
    return {
        "aceito": bool(atual.aceito),
        "versao": atual.versao,
        "aceito_em": atual.aceito_em,
        "usuario_id": atual.usuario_id,
    }


def aceitar_termo(
    db: Session,
    *,
    filial_id: int,
    usuario_id: int,
    aceito: bool,
    versao: str,
    ip: str | None = None,
) -> dict:
    if aceito is False:
        # RF-LG-02: desativar — auditoria registra a retratação.
        registro = TermoBackup(
            filial_id=tenants.filial_de_gravacao(db, filial_id),
            versao=versao,
            aceito=False,
            usuario_id=usuario_id,
            ip=ip,
        )
        db.add(registro)
        db.commit()
        return termo(db, filial_id=filial_id)
    cfg = _config(db, filial_id)
    assert cfg is not None  # criar=True
    cfg.neon_espelho = True
    registro = TermoBackup(
        filial_id=tenants.filial_de_gravacao(db, filial_id),
        versao=versao or _TERMO_VERSAO,
        aceito=True,
        usuario_id=usuario_id,
        ip=ip,
    )
    db.add(registro)
    db.commit()
    return termo(db, filial_id=filial_id)


def _pg_bin() -> Path:
    # Congelado: `parents[3]/.dev/...` apontava para dentro do bundle e o
    # pg_dump nunca era encontrado; a raiz frozen-aware é a do instalador
    # ({app}\postgres, irmã do exe) — mesma fonte do garantir_postgres.
    candidatos = [
        raiz_do_postgres() / "pgsql" / "bin",
        Path(__file__).resolve().parents[3] / ".dev" / "postgres" / "pgsql" / "bin",
    ]
    for pasta in candidatos:
        if (pasta / "pg_dump.exe").exists():
            return pasta
    return candidatos[0]


def destino_padrao() -> Path:
    if getattr(sys, "frozen", False):
        # {app}\PrintGestAPI\.dev\backups (pré-criado pelo instalador com
        # ACL users-modify nas [Dirs] do .iss).
        raiz = Path(sys.executable).resolve().parent / ".dev" / "backups"
    else:
        raiz = Path(__file__).resolve().parents[3] / ".dev" / "backups"
    raiz.mkdir(parents=True, exist_ok=True)
    return raiz


def executar_backup(db: Session, *, filial_id: int, usuario_id: int) -> dict:
    """pg_dump -Fc em destino local. Nunca apaga o dump anterior."""
    cfg = _config(db, filial_id)
    assert cfg is not None  # criar=True
    destino = Path(cfg.destino) if cfg.destino else destino_padrao()
    destino.mkdir(parents=True, exist_ok=True)
    carimbo = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    arquivo = destino / f"printgest_{filial_id}_{carimbo}.dump"
    agora = datetime.now(UTC)

    url = settings.database_url
    # psycopg/SQLAlchemy → URL aceita pelo pg_dump (sem o driver '+psycopg').
    # A senha vai por PGPASSWORD no ambiente, nunca no argv (linha de comando
    # do processo é legível por outras ferramentas locais).
    partes = urlsplit(url.replace("postgresql+psycopg://", "postgresql://", 1))
    host = partes.hostname or ""
    netloc = f"{host}:{partes.port}" if partes.port else host
    if partes.username:
        netloc = f"{partes.username}@{netloc}"
    url_cli = urlunsplit(partes._replace(netloc=netloc))
    ambiente = {**os.environ, "PGPASSWORD": unquote(partes.password or "")}
    binario = _pg_bin() / "pg_dump.exe"
    try:
        comando = [str(binario), "-Fc", "-f", str(arquivo), url_cli]
        processo = subprocess.run(
            comando,
            capture_output=True,
            text=True,
            timeout=600,
            check=False,  # código de retorno é inspecionado logo abaixo
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env=ambiente,
        )
        ok = processo.returncode == 0 and arquivo.exists()
        tamanho = arquivo.stat().st_size if arquivo.exists() else None
        mensagem = (
            "Backup local concluído."
            if ok
            else f"pg_dump falhou: {(processo.stderr or 'erro desconhecido')[:300]}"
        )
    except (OSError, subprocess.SubprocessError) as exc:
        ok, tamanho = False, None
        mensagem = f"Falha ao executar pg_dump: {type(exc).__name__}."
    cfg.ultimo_backup_em = agora
    cfg.ultimo_backup_ok = ok
    cfg.ultimo_backup_tamanho = tamanho
    db.commit()
    # O espelho no Neon é só flag + termo (nenhum envio implementado): o
    # resultado não pode sugerir que algo foi copiado para a nuvem.
    aviso = None
    if cfg.neon_espelho:
        aviso = (
            "Espelho no Neon não disponível nesta versão: dump apenas local "
            "(aceite do termo registrado, nenhum envio foi feito)."
        )
    return {
        "ok": ok,
        "caminho": str(arquivo) if ok else None,
        "tamanho": tamanho,
        "mensagem": mensagem,
        "executado_em": agora,
        "aviso": aviso,
    }


def script_restauracao(*, arquivo: str, recriar: bool = False) -> dict:
    """Comando de restore para suporte: argv SEM senha + env com PGPASSWORD.

    Antes a URL completa (com a senha) ia como argumento; agora o comando
    carrega só usuário/host/banco e a senha trafega pelo ambiente do
    processo que o executar — quem imprimir/logar o dict não vaza segredo
    na lista de argumentos.
    """
    binario = _pg_bin() / "pg_restore.exe"
    partes_url = urlsplit(
        settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    )
    host = partes_url.hostname or ""
    netloc = f"{host}:{partes_url.port}" if partes_url.port else host
    if partes_url.username:
        netloc = f"{partes_url.username}@{netloc}"
    url_sem_senha = urlunsplit(partes_url._replace(netloc=netloc))
    return {
        "comando": [
            str(binario),
            "--clean",
            "--if-exists",
            "-d",
            url_sem_senha,
            arquivo,
        ],
        "env": {"PGPASSWORD": unquote(partes_url.password or "")},
    }


def rotacionar(db: Session, *, filial_id: int) -> int:
    """Remove dumps antigos DESTE tenant, respeitando retenção."""
    cfg = _config(db, filial_id)
    assert cfg is not None  # criar=True
    pasta = Path(cfg.destino) if cfg.destino else destino_padrao()
    if not pasta.is_dir():
        return 0
    limite = datetime.now(UTC) - timedelta(days=int(cfg.retencao_dias or 14))
    removidos = 0
    prefixo = f"printgest_{filial_id}_"
    for arquivo in pasta.glob(f"{prefixo}*.dump"):
        criado = datetime.fromtimestamp(arquivo.stat().st_mtime, tz=UTC)
        if criado < limite:
            arquivo.unlink()
            removidos += 1
    return removidos
