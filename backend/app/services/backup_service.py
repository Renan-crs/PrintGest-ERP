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

import logging
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.fuso import data_local, fuso_da_unidade
from app.core.postgres_embarcado import raiz_do_postgres
from app.models.plataforma import BackupConfig, TermoBackup
from app.services import tenants

_TERMO_VERSAO = "1.0"

logger = logging.getLogger(__name__)

_GB = 1024**3
# RF-DB-06..10: limiares de disco do destino de backup/dados.
_DISCO_ALERTA_PERCENTUAL = 20.0
_DISCO_ALERTA_BYTES = 10 * _GB
_DISCO_CRITICO_PERCENTUAL = 10.0
_DISCO_CRITICO_BYTES = 5 * _GB
_DISCO_BLOQUEIO_BYTES = 2 * _GB
# RF-BK-14: sem backup válido há mais de 24h alerta; mais de 72h, crítico.
_ALERTA_BACKUP_HORAS = 24.0
_CRITICO_BACKUP_HORAS = 72.0
# Falha no agendado não vira martelada a cada ciclo: nova tentativa em 30 min.
_RETRY_AGENDADO = timedelta(minutes=30)
_ULTIMAS_TENTATIVAS: dict[int, datetime] = {}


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


def nivel_disco(total: int, livre: int) -> str:
    """RF-DB-06..10: 'ok' | 'alerta' | 'critico' | 'bloqueio'.

    Alerta com <=20% OU <10GB livres; crítico com <=10% OU <5GB;
    bloqueio (backup não grava) abaixo de 2GB livres.
    """
    if livre < _DISCO_BLOQUEIO_BYTES:
        return "bloqueio"
    percentual = (livre / total * 100) if total else 100.0
    if percentual <= _DISCO_CRITICO_PERCENTUAL or livre < _DISCO_CRITICO_BYTES:
        return "critico"
    if percentual <= _DISCO_ALERTA_PERCENTUAL or livre < _DISCO_ALERTA_BYTES:
        return "alerta"
    return "ok"


def _caminho_existente(caminho: Path) -> Path:
    """Ancestral existente mais próximo (para medir disco sem criar nada)."""
    atual = caminho
    while not atual.exists() and atual.parent != atual:
        atual = atual.parent
    return atual


def estado_disco(caminho: Path) -> dict:
    """Espaço livre/nível do volume do caminho (shutil.disk_usage)."""
    try:
        uso = shutil.disk_usage(_caminho_existente(caminho))
    except OSError:
        return {
            "total_bytes": None,
            "livre_bytes": None,
            "percentual_livre": None,
            "nivel": "desconhecido",
        }
    return {
        "total_bytes": uso.total,
        "livre_bytes": uso.free,
        "percentual_livre": round(uso.free / uso.total * 100, 2) if uso.total else None,
        "nivel": nivel_disco(uso.total, uso.free),
    }


def _alerta_backup(
    ultimo_valido: datetime | None, agora: datetime
) -> tuple[str, float | None]:
    """RF-BK-14: (nível, idade em horas) do último backup válido."""
    if ultimo_valido is None:
        return "critico", None
    if ultimo_valido.tzinfo is None:
        ultimo_valido = ultimo_valido.replace(tzinfo=UTC)
    idade = max(0.0, (agora - ultimo_valido).total_seconds() / 3600)
    if idade > _CRITICO_BACKUP_HORAS:
        return "critico", idade
    if idade > _ALERTA_BACKUP_HORAS:
        return "alerta", idade
    return "ok", idade


def status_backup(
    db: Session, *, filial_id: int, agora: datetime | None = None
) -> dict:
    """Status/alertas de backup + disco, para o painel (RF-BK-14/RF-DB)."""
    cfg = _config(db, filial_id, criar=False)
    agora = agora or datetime.now(UTC)
    ultimo_valido = (
        cfg.ultimo_backup_em if cfg is not None and cfg.ultimo_backup_ok else None
    )
    nivel, idade = _alerta_backup(ultimo_valido, agora)
    destino = Path(cfg.destino) if cfg is not None and cfg.destino else None
    if destino is None:
        # Sem criar diretório num GET: mede o volume do destino padrão.
        destino = (
            Path(sys.executable).resolve().parent / ".dev" / "backups"
            if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parents[3] / ".dev" / "backups"
        )
    return {
        "ultimo_backup_valido_em": ultimo_valido,
        "idade_ultimo_backup_horas": round(idade, 2) if idade is not None else None,
        "alerta_backup": nivel,
        "disco": estado_disco(destino),
    }


def status_geral(db: Session, *, agora: datetime | None = None) -> dict:
    """Pior alerta de backup/disco entre as configs do inquilino (diagnóstico)."""
    filiais = tenants.filiais_do_tenant(db)
    consulta = db.query(BackupConfig)
    if filiais:
        consulta = consulta.filter(BackupConfig.filial_id.in_(filiais))
    configs = consulta.all()
    agora = agora or datetime.now(UTC)
    if not configs:
        nivel, idade = _alerta_backup(None, agora)
        return {
            "alerta_backup": nivel,
            "idade_ultimo_backup_horas": idade,
            "disco": estado_disco(Path.cwd()),
        }
    ordem = {"ok": 0, "alerta": 1, "critico": 2}
    pior: dict | None = None
    for cfg in configs:
        st = status_backup(db, filial_id=cfg.filial_id, agora=agora)
        if pior is None or ordem[st["alerta_backup"]] > ordem[pior["alerta_backup"]]:
            pior = st
    assert pior is not None
    return {
        "alerta_backup": pior["alerta_backup"],
        "idade_ultimo_backup_horas": pior["idade_ultimo_backup_horas"],
        "disco": pior["disco"],
    }


def obter(db: Session, *, filial_id: int) -> dict:
    # Leitura pura: NÃO cria a config (a semente é da escrita `configurar`).
    # Criar no GET levantaria 409 num inquilino sem matriz — um GET não pode
    # falhar por causa de um cadastro de escrita ausente. Sem config, devolve
    # os defaults que o agendador usará + o alerta de "nunca fez backup".
    cfg = _config(db, filial_id, criar=False)
    status = status_backup(db, filial_id=filial_id)
    if cfg is None:
        return {
            "id": None,
            "filial_id": filial_id,
            "horario": "02:00",
            "retencao_dias": 14,
            "destino": None,
            "neon_espelho": False,
            "ultimo_backup_em": None,
            "ultimo_backup_ok": None,
            "ultimo_backup_tamanho": None,
            "ultimo_envio_neon_em": None,
            "ultimo_envio_neon_ok": None,
            **status,
        }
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
        **status,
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
    if destino:
        # RF-BK-06: destino precisa existir E aceitar escrita agora; um
        # caminho de rede que some depois cai na contingência local.
        # Espaço não barra a configuração (o disco pode liberar até o
        # horário); quem bloqueia por <2GB é a execução do backup.
        problema = _problema_destino(Path(destino), criar=False, exigir_espaco=False)
        if problema:
            raise HTTPException(400, problema)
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


def _pastas_pg() -> list[Path]:
    # Congelado: `parents[3]/.dev/...` apontava para dentro do bundle e o
    # pg_dump nunca era encontrado; a raiz frozen-aware é a do instalador
    # ({app}\postgres, irmã do exe) — mesma fonte do garantir_postgres.
    return [
        raiz_do_postgres() / "pgsql" / "bin",
        Path(__file__).resolve().parents[3] / ".dev" / "postgres" / "pgsql" / "bin",
    ]


def _pg_bin() -> Path:
    for pasta in _pastas_pg():
        if (pasta / "pg_dump.exe").exists() or (pasta / "pg_dump").exists():
            return pasta
    return _pastas_pg()[0]


def _binario(nome: str) -> Path:
    """pg_dump/pg_restore embarcado (.exe no Windows) ou do PATH."""
    for pasta in _pastas_pg():
        for candidato in (pasta / f"{nome}.exe", pasta / nome):
            if candidato.exists():
                return candidato
    do_path = shutil.which(nome) or shutil.which(f"{nome}.exe")
    if do_path:
        return Path(do_path)
    return _pastas_pg()[0] / f"{nome}.exe"


def destino_padrao() -> Path:
    if getattr(sys, "frozen", False):
        # {app}\PrintGestAPI\.dev\backups (pré-criado pelo instalador com
        # ACL users-modify nas [Dirs] do .iss).
        raiz = Path(sys.executable).resolve().parent / ".dev" / "backups"
    else:
        raiz = Path(__file__).resolve().parents[3] / ".dev" / "backups"
    raiz.mkdir(parents=True, exist_ok=True)
    _restringir_permissoes(raiz, diretorio=True)
    return raiz


def _restringir_permissoes(caminho: Path, *, diretorio: bool = False) -> None:
    """Dump tem hashes/dados pessoais: 600/700 onde a plataforma permite.

    POSIX: chmod direto. Windows: o instalador já aplica ACL no diretório
    padrão ([Dirs] do .iss) e chmod não expressa ACL — não inventamos
    criptografia caseira; a proteção é permissão + destino sob controle
    do operador (registrado no CHANGELOG).
    """
    if os.name != "posix":
        return
    try:
        caminho.chmod(0o700 if diretorio else 0o600)
    except OSError:
        logger.warning("Não foi possível restringir permissões de %s", caminho)


def _problema_destino(
    destino: Path, *, criar: bool, exigir_espaco: bool = True
) -> str | None:
    """RF-BK-06: destino existe/criável, aceita escrita e tem espaço mínimo."""
    try:
        if criar:
            destino.mkdir(parents=True, exist_ok=True)
        if not destino.is_dir():
            return "O diretório de destino não existe."
        sonda = destino / f".printgest_backup_sonda_{os.getpid()}"
        sonda.write_bytes(b"ok")
        sonda.unlink()
    except OSError:
        return "O diretório de destino não aceita escrita."
    disco = estado_disco(destino)
    if exigir_espaco and disco["nivel"] == "bloqueio":
        return "Espaço livre insuficiente no destino (menos de 2 GB)."
    return None


def _resolver_destino(cfg: BackupConfig) -> tuple[Path | None, bool, str | None]:
    """(destino, contingencia, aviso) — RF-BK-07.

    Destino configurado (ex.: rede) indisponível/sem escrita/sem espaço NÃO
    é recriado silenciosamente como pasta local: cai para o destino padrão
    local e o ocorrido é registrado (log + aviso no resultado).
    """
    if not cfg.destino:
        padrao = destino_padrao()
        problema = _problema_destino(padrao, criar=True)
        return (None, False, problema) if problema else (padrao, False, None)
    configurado = Path(cfg.destino)
    problema = _problema_destino(configurado, criar=False)
    if problema is None:
        return configurado, False, None
    logger.error(
        "Destino de backup configurado indisponível (%s): %s "
        "Usando contingência local.",
        configurado,
        problema,
    )
    padrao = destino_padrao()
    problema_padrao = _problema_destino(padrao, criar=True)
    if problema_padrao:
        return (
            None,
            True,
            (
                f"Destino configurado indisponível ({problema}) e contingência "
                f"local também falhou: {problema_padrao}"
            ),
        )
    return (
        padrao,
        True,
        (
            f"Destino configurado indisponível ({problema}); backup gravado na "
            "contingência local."
        ),
    )


def _validar_dump(arquivo: Path) -> dict:
    """Integridade pós-dump: `pg_restore --list` lê o TOC do arquivo -Fc.

    Sem pg_restore disponível, o backup não é descartado, mas sai
    sinalizado como não validado — nunca fingimos validação que não houve.
    """
    binario = _binario("pg_restore")
    if not binario.exists():
        logger.warning(
            "pg_restore não encontrado (%s): backup %s sem validação de integridade.",
            binario,
            arquivo,
        )
        return {"validado": False, "disponivel": False, "ok": None}
    try:
        processo = subprocess.run(
            [str(binario), "--list", str(arquivo)],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.exception("Falha ao validar dump %s com pg_restore --list", arquivo)
        return {
            "validado": False,
            "disponivel": True,
            "ok": False,
            "erro": type(exc).__name__,
        }
    ok = processo.returncode == 0 and bool((processo.stdout or "").strip())
    if not ok:
        logger.error(
            "Dump %s reprovado no pg_restore --list (rc=%s): %s",
            arquivo,
            processo.returncode,
            (processo.stderr or "")[:300],
        )
    return {"validado": ok, "disponivel": True, "ok": ok}


def executar_backup(
    db: Session, *, filial_id: int, usuario_id: int | None = None
) -> dict:
    """pg_dump -Fc validado, em qualquer estado de licença (RF-BK-05).

    Manual ou agendado (`usuario_id=None`): destino configurado fora do ar
    cai na contingência local; dump reprovado no `pg_restore --list` não
    conta como backup válido (arquivo renomeado `.invalido` p/ suporte).
    """
    cfg = _config(db, filial_id)
    assert cfg is not None  # criar=True
    agora = datetime.now(UTC)
    destino, contingencia, aviso_destino = _resolver_destino(cfg)
    avisos = [aviso_destino] if aviso_destino else []
    if destino is None:
        cfg.ultimo_backup_em = agora
        cfg.ultimo_backup_ok = False
        cfg.ultimo_backup_tamanho = None
        db.commit()
        return {
            "ok": False,
            "caminho": None,
            "tamanho": None,
            "mensagem": aviso_destino or "Destino de backup indisponível.",
            "executado_em": agora,
            "aviso": aviso_destino,
            "contingencia": contingencia,
            "validado": False,
        }
    carimbo = agora.strftime("%Y%m%d_%H%M%S")
    arquivo = destino / f"printgest_{filial_id}_{carimbo}.dump"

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
    binario = _binario("pg_dump")
    validado = False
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
        if ok:
            _restringir_permissoes(arquivo)
            validacao = _validar_dump(arquivo)
            validado = bool(validacao["validado"])
            if validacao["ok"] is False:
                # Dump corrompido não conta como válido: sai do caminho de
                # restore/ rotação e fica sinalizado para suporte.
                invalido = arquivo.with_suffix(".dump.invalido")
                try:
                    arquivo.replace(invalido)
                except OSError:
                    arquivo.unlink(missing_ok=True)
                ok, tamanho = False, None
                mensagem = (
                    "Backup reprovado na validação de integridade "
                    "(pg_restore --list); arquivo sinalizado como .invalido."
                )
            elif not validacao["disponivel"]:
                avisos.append(
                    "Validação de integridade não executada: pg_restore "
                    "indisponível neste servidor."
                )
    except (OSError, subprocess.SubprocessError) as exc:
        ok, tamanho = False, None
        mensagem = f"Falha ao executar pg_dump: {type(exc).__name__}."
    cfg.ultimo_backup_em = agora
    cfg.ultimo_backup_ok = ok
    cfg.ultimo_backup_tamanho = tamanho
    db.commit()
    if ok:
        # Retenção roda junto do backup (antes só pelo endpoint manual).
        try:
            _rotacionar_pasta(destino, filial_id, int(cfg.retencao_dias or 14))
        except OSError:
            logger.exception("Falha na rotação de backups antigos em %s", destino)
    # O espelho no Neon é só flag + termo (nenhum envio implementado): o
    # resultado não pode sugerir que algo foi copiado para a nuvem.
    if cfg.neon_espelho:
        avisos.append(
            "Espelho no Neon não disponível nesta versão: dump apenas local "
            "(aceite do termo registrado, nenhum envio foi feito)."
        )
    return {
        "ok": ok,
        "caminho": str(arquivo) if ok else None,
        "tamanho": tamanho,
        "mensagem": mensagem,
        "executado_em": agora,
        "aviso": " ".join(avisos) if avisos else None,
        "contingencia": contingencia,
        "validado": validado,
    }


def script_restauracao(*, arquivo: str, recriar: bool = False) -> dict:
    """Comando de restore para suporte: argv SEM senha + env com PGPASSWORD.

    Antes a URL completa (com a senha) ia como argumento; agora o comando
    carrega só usuário/host/banco e a senha trafega pelo ambiente do
    processo que o executar — quem imprimir/logar o dict não vaza segredo
    na lista de argumentos.
    """
    binario = _binario("pg_restore")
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


def _rotacionar_pasta(pasta: Path, filial_id: int, retencao_dias: int) -> int:
    if not pasta.is_dir():
        return 0
    limite = datetime.now(UTC) - timedelta(days=retencao_dias)
    removidos = 0
    prefixo = f"printgest_{filial_id}_"
    for padrao in (f"{prefixo}*.dump", f"{prefixo}*.dump.invalido"):
        for arquivo in pasta.glob(padrao):
            criado = datetime.fromtimestamp(arquivo.stat().st_mtime, tz=UTC)
            if criado < limite:
                arquivo.unlink()
                removidos += 1
    return removidos


def rotacionar(db: Session, *, filial_id: int) -> int:
    """Remove dumps antigos DESTE tenant, respeitando retenção."""
    cfg = _config(db, filial_id)
    assert cfg is not None  # criar=True
    pasta = Path(cfg.destino) if cfg.destino else destino_padrao()
    return _rotacionar_pasta(pasta, filial_id, int(cfg.retencao_dias or 14))


# ------------------------------------------------------------- agendador


def _parse_horario(valor: str | None) -> time:
    try:
        horas, minutos = (valor or "02:00").split(":")
        return time(int(horas), int(minutos))
    except (ValueError, TypeError):
        return time(2, 0)


def deve_executar_agendado(
    cfg: BackupConfig,
    agora: datetime,
    ultima_tentativa: datetime | None = None,
) -> bool:
    """Diário no horário local configurado, uma vez por dia (com catch-up).

    `agora` em qualquer fuso; a comparação é no fuso da unidade. Backup
    válido já feito hoje não repete; servidor que sobe depois do horário
    executa na primeira checagem; falha recente aguarda o retry de 30 min
    em vez de martelar a cada ciclo do loop.
    """
    local = agora.astimezone(fuso_da_unidade())
    if local.timetz().replace(tzinfo=None) < _parse_horario(cfg.horario):
        return False
    if (
        cfg.ultimo_backup_ok
        and cfg.ultimo_backup_em is not None
        and data_local(cfg.ultimo_backup_em) == local.date()
    ):
        return False
    # Só espaça quando a última tentativa não gerou backup válido hoje
    # (o caso válido já saiu acima).
    return not (
        ultima_tentativa is not None and agora - ultima_tentativa < _RETRY_AGENDADO
    )


def executar_agendados(db: Session, *, agora: datetime | None = None) -> list[dict]:
    """Um ciclo do agendador: backups devidos das filiais do inquilino.

    Sem nenhuma config, semeia a padrão (02:00, retenção 14d) na matriz —
    instalação existente passa a ter backup diário sem abrir a tela. Falha
    de uma filial não impede as outras nem derruba o servidor.
    """
    agora = agora or datetime.now(UTC)
    filiais = tenants.filiais_do_tenant(db)
    consulta = db.query(BackupConfig)
    if filiais:
        consulta = consulta.filter(BackupConfig.filial_id.in_(filiais))
    configs = consulta.all()
    if not configs:
        try:
            filial_id = tenants.filial_de_gravacao(db, None)
        except Exception:
            logger.exception(
                "Agendador de backup: sem filial para semear a config padrão"
            )
            return []
        if filial_id is None:
            return []
        cfg = _config(db, filial_id)
        db.commit()
        configs = [cfg] if cfg is not None else []
    resultados: list[dict] = []
    for cfg in configs:
        if not deve_executar_agendado(
            cfg, agora, _ULTIMAS_TENTATIVAS.get(cfg.filial_id)
        ):
            continue
        _ULTIMAS_TENTATIVAS[cfg.filial_id] = agora
        try:
            resultado = executar_backup(db, filial_id=cfg.filial_id, usuario_id=None)
        except Exception:
            db.rollback()
            logger.exception(
                "Backup agendado falhou (filial=%s); nova tentativa em %s min",
                cfg.filial_id,
                int(_RETRY_AGENDADO.total_seconds() // 60),
            )
            continue
        logger.info(
            "Backup agendado filial=%s ok=%s contingencia=%s validado=%s",
            cfg.filial_id,
            resultado.get("ok"),
            resultado.get("contingencia"),
            resultado.get("validado"),
        )
        resultados.append(resultado)
    return resultados
