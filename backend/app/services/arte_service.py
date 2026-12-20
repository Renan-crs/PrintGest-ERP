"""Arte, prova e aprovação (M3, PRD v3.0 §3.5).

Ciclo: **upload da arte** (v1, v2…) → **envio da prova** (link para o
cliente) → **decisão** (aprovada / ajuste com comentários) → produção
liberada quando aprovada (regra configurável por produto).

Arquivos ficam em `uploads/{os_id}/` no disco local; o caminho e o hash
SHA-256 vão para `arte_versao` (NFR de arquivos: tipo, tamanho e hash;
extensões executáveis bloqueadas).
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import hash_token
from app.models.enums import DecisaoArte, StatusOs, TipoLinkPublico, TipoOs
from app.models.movimento import (
    ArteAprovacao,
    ArteVersao,
    LinkPublico,
    OrdemServico,
)
from app.services import tenants

logger = logging.getLogger(__name__)

# Extensões permitidas (§3.5: "extensões executáveis bloqueadas")
_EXTENSOES_BLOQUEADAS = {
    ".exe",
    ".bat",
    ".cmd",
    ".sh",
    ".ps1",
    ".msi",
    ".dll",
    ".com",
    ".scr",
    ".vbs",
    ".js",
}
_MAX_TAMANHO = 50 * 1024 * 1024  # 50 MB


def _pasta_uploads(os_id: int) -> Path:
    """Arquivos ficam em `<raiz>/uploads/{os_id}/` (caminho em `arte_versao`)."""
    base = Path(__file__).resolve().parents[2] / "uploads" / str(os_id)
    base.mkdir(parents=True, exist_ok=True)
    return base


def _validar_arquivo(nome: str, tamanho: int) -> None:
    ext = Path(nome).suffix.lower()
    if ext in _EXTENSOES_BLOQUEADAS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Extensão {ext} não é permitida para arte.",
        )
    if tamanho > _MAX_TAMANHO:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Arquivo maior que {_MAX_TAMANHO // (1024 * 1024)} MB.",
        )
    if tamanho <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Arquivo vazio.",
        )


def enviar_versao(
    db: Session,
    *,
    os_id: int,
    filial_id: int,
    usuario_id: int,
    arquivo: UploadFile,
) -> ArteVersao:
    """Faz upload de uma nova versão da arte (v1, v2… — auto-incremento)."""
    os_obj = (
        db.query(OrdemServico)
        .filter(
            OrdemServico.id == os_id,
            OrdemServico.ativo.is_(True),
            tenants.criterio_filial(db, OrdemServico.filial_id, filial_id),
        )
        .first()
    )
    if not os_obj:
        raise HTTPException(status_code=404, detail="Ordem de serviço não encontrada.")

    # 0.6.36: lê no máximo limite+1 bytes: deteta excesso sem carregar um
    # upload gigante inteiro na memória antes de validar.
    pedacos: list[bytes] = []
    lido = 0
    while lido <= _MAX_TAMANHO:
        pedaco = arquivo.file.read(min(1024 * 1024, _MAX_TAMANHO + 1 - lido))
        if not pedaco:
            break
        pedacos.append(pedaco)
        lido += len(pedaco)
    conteudo = b"".join(pedacos)
    _validar_arquivo(arquivo.filename or "sem-nome", len(conteudo))
    hash_sha256 = hashlib.sha256(conteudo).hexdigest()

    # M3: sanitize filename to prevent path traversal
    nome_arquivo = Path(arquivo.filename or f"versao_{os_id}").name

    # 0.6.39: serializa a numeração de versões da MESMA OS (uq os_id+versao).
    # Dois uploads simultâneos calculavam a mesma "próxima" e o perdedor
    # estourava 500 no commit, deixando arquivo órfão no disco.
    db.query(OrdemServico).filter(
        OrdemServico.id == os_id
    ).with_for_update().first()
    db.refresh(os_obj)
    ultima = (
        db.query(ArteVersao)
        .filter(ArteVersao.os_id == os_id)
        .order_by(ArteVersao.versao.desc())
        .first()
    )
    proxima = (ultima.versao + 1) if ultima else 1

    # grava no disco - nome_arquivo sanitized for safety
    pasta = _pasta_uploads(os_id)
    destino = pasta / f"v{proxima}_{nome_arquivo}"
    destino.write_bytes(conteudo)

    versao = ArteVersao(
        # A versão da arte fica na filial da PRÓPRIA O.S. (é a dona do
        # arquivo): o gestor/matriz pode enviar arte de uma O.S. de filial
        # irmã, mas a versão precisa nascer junto — na matriz, a filial da
        # O.S. não enxergaria a versão (filtro por filial).
        filial_id=os_obj.filial_id,
        os_id=os_id,
        versao=proxima,
        nome_arquivo=nome_arquivo,  # safe filename for display
        caminho=str(destino),
        hash_sha256=hash_sha256,
        tamanho_bytes=len(conteudo),
        criado_por=usuario_id,
    )
    db.add(versao)
    try:
        db.flush()  # estado_arte precisa ver a versão nova na mesma transação
        _avancar_status_por_arte(db, os_obj)
        db.commit()
    except IntegrityError as exc:
        # Defesa em profundidade do lock: nunca 500 nem arquivo órfão.
        db.rollback()
        destino.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Outra versão da arte foi enviada ao mesmo tempo; tente novamente.",
        ) from exc
    db.refresh(versao)
    return versao


def _avancar_status_por_arte(db: Session, os_obj: OrdemServico) -> None:
    """M3 (§3.5): o status da OS incorpora o estado da arte.

    Só age em OS (orçamento tem fluxo próprio) e apenas nos estados
    pré-aprovação — depois que a OS avançou (aprovado, produção…),
    reenvios e decisões não regredim o status. O chamador deve dar
    `flush()` na alteração da arte antes: `estado_arte` consulta o banco.
    """
    if os_obj.tipo != TipoOs.OS:
        return
    if os_obj.status not in (
        StatusOs.ABERTO,
        StatusOs.AGUARDANDO_ARTE,
        StatusOs.AGUARDANDO_APROVACAO,
    ):
        return
    estado = estado_arte(db, os_id=os_obj.id)
    anterior = os_obj.status
    if estado == "aprovada":
        os_obj.status = StatusOs.APROVADO
    elif estado == "aguardando_aprovacao":
        os_obj.status = StatusOs.AGUARDANDO_APROVACAO
    elif estado == "ajuste_solicitado":
        os_obj.status = StatusOs.AGUARDANDO_ARTE
    # "sem_arte" não muda status: nada foi enviado ainda.
    # 0.6.36: o status derivado da arte também reflete no quadro de Projetos
    # (antes o cartão ficava na lista antiga até outra ação sincronizar).
    if os_obj.status != anterior:
        from app.services import os_service

        try:
            os_service._sincronizar_quadro(db, os_obj, None)
        except Exception:  # espelho nunca derruba o upload/decisão
            logger.exception("Falha ao sincronizar OS %s no quadro", os_obj.id)


def listar_versoes(db: Session, *, os_id: int, filial_id: int) -> list[ArteVersao]:
    return (
        db.query(ArteVersao)
        .join(OrdemServico)
        .filter(
            ArteVersao.os_id == os_id,
            tenants.criterio_filial(db, OrdemServico.filial_id, filial_id),
        )
        .order_by(ArteVersao.versao.desc())
        .all()
    )


def registrar_decisao(
    db: Session,
    *,
    versao_id: int,
    filial_id: int,
    decisao: DecisaoArte,
    comentarios: str | None = None,
    ip: str | None = None,
    usuario_id: int | None = None,
) -> ArteAprovacao:
    """Registra a decisão do cliente sobre uma versão (aprovada / ajuste)."""
    versao = (
        db.query(ArteVersao)
        .filter(
            ArteVersao.id == versao_id,
            tenants.criterio_filial(db, ArteVersao.filial_id, filial_id),
        )
        .first()
    )
    if not versao:
        raise HTTPException(status_code=404, detail="Versão da arte não encontrada.")

    if decisao == DecisaoArte.AJUSTE and not (comentarios or "").strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Informe o ajuste solicitado pelo cliente.",
        )

    aprovacao = ArteAprovacao(
        # A decisão fica na filial da VERSÃO (mesma filial da O.S.).
        filial_id=versao.filial_id,
        versao_id=versao_id,
        decisao=decisao.value,
        comentarios=comentarios,
        ip=ip,
        criado_por=usuario_id,
    )
    db.add(aprovacao)
    db.flush()  # estado_arte precisa ver a decisão na mesma transação
    _avancar_status_por_arte(db, versao.os)
    db.commit()
    db.refresh(aprovacao)
    return aprovacao


def estado_arte(db: Session, *, os_id: int) -> str:
    """Estado derivado da arte da OS (§3.5).

    Estados: `sem_arte` | `aguardando_aprovacao` | `ajuste_solicitado` |
    `aprovada`. O status da OS incorpora "Aguardando arte" e
    "Aguardando aprovação" a partir daqui.
    """
    versoes = (
        db.query(ArteVersao)
        .filter(ArteVersao.os_id == os_id)
        .order_by(ArteVersao.versao.desc())
        .all()
    )
    if not versoes:
        return "sem_arte"

    ultima = versoes[0]
    decisao = (
        db.query(ArteAprovacao)
        .filter(ArteAprovacao.versao_id == ultima.id)
        .order_by(ArteAprovacao.criado_em.desc())
        .first()
    )
    if decisao is None:
        return "aguardando_aprovacao"
    if decisao.decisao == DecisaoArte.APROVADA.value:
        return "aprovada"
    return "ajuste_solicitado"


def gerar_link(
    db: Session,
    *,
    os_id: int,
    filial_id: int,
    tipo: TipoLinkPublico = TipoLinkPublico.PROVA,
    expira_horas: int = 72,
) -> dict:
    """Gera um link público com token aleatório e expiração (§3.5).

    O relay hospedado (D-03) resolve o token; aqui ficam o token e a
    expiração. Uso único: quando `usado=True`, o token morre.

    O link nasce na filial da PRÓPRIA O.S. (é a dona do arquivo): o
    gestor/matriz pode gerar prova de uma O.S. de filial irmã, mas o link
    precisa ficar junto da O.S. — e a O.S. precisa existir no escopo do
    usuário (sem isso, dava para gerar link para O.S. de outra empresa).
    """
    os_obj = (
        db.query(OrdemServico)
        .filter(
            OrdemServico.id == os_id,
            OrdemServico.ativo.is_(True),
            tenants.criterio_filial(db, OrdemServico.filial_id, filial_id),
        )
        .first()
    )
    if os_obj is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ordem de serviço não encontrada.",
        )
    # 0.6.36: um link vivo por OS — gerar outro revoga os anteriores (o
    # cliente nunca fica com duas provas válidas da mesma OS).
    _revogar_abertos(db, os_id=os_id)
    token_claro = secrets.token_urlsafe(32)
    link = LinkPublico(
        filial_id=os_obj.filial_id,
        os_id=os_id,
        # Só o SHA-256 em repouso: vazamento do banco não entrega link vivo
        # (conferência futura por hash, como a sessão de usuário).
        token=hash_token(token_claro),
        tipo=tipo.value,
        expira_em=datetime.now(UTC) + timedelta(hours=expira_horas),
    )
    db.add(link)
    db.commit()
    # 0.6.36: o token claro NÃO é atribuído ao objeto ORM (um flush posterior
    # na mesma sessão persistiria o valor em claro); volta só no dicionário.
    return {"token": token_claro, "tipo": link.tipo, "expira_em": link.expira_em}


def _revogar_abertos(db: Session, *, os_id: int) -> int:
    """Marca como usados os links ainda válidos da OS (revogação)."""
    return (
        db.query(LinkPublico)
        .filter(LinkPublico.os_id == os_id, LinkPublico.usado.is_(False))
        .update({LinkPublico.usado: True}, synchronize_session=False)
    )


def revogar_links(db: Session, *, os_id: int, filial_id: int) -> int:
    """Revoga os links públicos vivos da OS (0.6.36).

    A OS precisa existir no escopo (excluída → 404, pela busca do router);
    revogar é idempotente e devolve quantos links foram invalidados.
    """
    os_obj = (
        db.query(OrdemServico)
        .filter(
            OrdemServico.id == os_id,
            OrdemServico.ativo.is_(True),
            tenants.criterio_filial(db, OrdemServico.filial_id, filial_id),
        )
        .first()
    )
    if os_obj is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ordem de serviço não encontrada.",
        )
    total = _revogar_abertos(db, os_id=os_id)
    db.commit()
    return total


def para_out_versao(versao: ArteVersao) -> dict:
    """Serializa uma versão para a resposta da API (sem o caminho no disco)."""
    return {
        "id": versao.id,
        "os_id": versao.os_id,
        "versao": versao.versao,
        "nome_arquivo": versao.nome_arquivo,
        "hash_sha256": versao.hash_sha256,
        "tamanho_bytes": versao.tamanho_bytes,
        "criado_em": versao.criado_em,
    }


def para_out_aprovacao(aprovacao: ArteAprovacao) -> dict:
    return {
        "id": aprovacao.id,
        "versao_id": aprovacao.versao_id,
        "decisao": aprovacao.decisao,
        "comentarios": aprovacao.comentarios,
        "ip": aprovacao.ip,
        "criado_em": aprovacao.criado_em,
    }
