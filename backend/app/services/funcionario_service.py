"""Serviço de Funcionário (PRD v3.0 §3.10 - primeiro acesso).

Quando um funcionário é cadastrado pelo admin, o sistema cria automaticamente
uma conta de usuário com login e flag de primeiro acesso. No primeiro login,
o funcionário deve definir sua senha.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import (
    gerar_codigo_primeiro_acesso,
    hash_password,
    normalizar_codigo_primeiro_acesso,
)
from app.models.cadastros import Funcionario
from app.models.core import Filial, Usuario, UsuarioSessao
from app.services import tenants


def usuario_vinculado(db: Session, funcionario: Funcionario) -> Usuario | None:
    """Usuário de login do funcionário, tolerando FKs legadas divergentes."""
    if funcionario.usuario_id:
        usuario = db.get(Usuario, funcionario.usuario_id)
        if usuario is not None:
            return usuario
    return db.query(Usuario).filter(Usuario.funcionario_id == funcionario.id).first()


def funcionario_vinculado(db: Session, usuario: Usuario) -> Funcionario | None:
    """Funcionário vinculado ao usuário, tolerando FKs legadas divergentes."""
    if usuario.funcionario_id:
        funcionario = db.get(Funcionario, usuario.funcionario_id)
        if funcionario is not None:
            return funcionario
    return db.query(Funcionario).filter(Funcionario.usuario_id == usuario.id).first()


def _propagar_identidade(origem: dict[str, Any], destino: object) -> None:
    """Copia somente os campos presentes (permite limpar e-mail com `None`)."""
    for campo in ("nome", "email"):
        if campo in origem:
            setattr(destino, campo, origem[campo])


def sincronizar_para_usuario(
    db: Session, funcionario: Funcionario, dados: dict[str, Any]
) -> Usuario | None:
    """PUT /funcionarios: nome/e-mail novos também valem na conta de login."""
    usuario = usuario_vinculado(db, funcionario)
    if usuario is not None:
        _propagar_identidade(dados, usuario)
    return usuario


def sincronizar_para_funcionario(
    db: Session, usuario: Usuario, dados: dict[str, Any]
) -> Funcionario | None:
    """PUT /usuarios: nome/e-mail novos também valem no cadastro do funcionário."""
    funcionario = funcionario_vinculado(db, usuario)
    if funcionario is not None:
        _propagar_identidade(dados, funcionario)
    return funcionario


def aplicar_estado_ativo(
    db: Session,
    *,
    funcionario: Funcionario | None = None,
    usuario: Usuario | None = None,
    ativo: bool,
) -> Usuario | None:
    """Ciclo de vida único do par funcionário+usuário.

    Desativar um lado desativa o outro e encerra as sessões abertas;
    reativar um lado reativa o outro (sessões encerradas não voltam).
    Não comita: a transação é de quem chamou.
    """
    if funcionario is None and usuario is not None:
        funcionario = funcionario_vinculado(db, usuario)
    if usuario is None and funcionario is not None:
        usuario = usuario_vinculado(db, funcionario)
    if funcionario is not None:
        funcionario.ativo = ativo
    if usuario is not None:
        usuario.ativo = ativo
        if not ativo:
            for sessao in (
                db.query(UsuarioSessao)
                .filter(
                    UsuarioSessao.usuario_id == usuario.id,
                    UsuarioSessao.encerrada.is_(False),
                )
                .all()
            ):
                sessao.encerrada = True
    return usuario


def criar_com_usuario(
    db: Session, modelo_funcionario: type[Funcionario], dados: dict[str, Any]
) -> Funcionario:
    """Cria funcionário e usuário vinculado (M3 §3.10)."""
    login = dados.pop("login", None)
    if not login:
        raise ValueError("O campo 'login' é obrigatório para cadastro de funcionário.")

    if tenants.usuario_por_login(db, login):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Já existe um usuário com o login '{login}'. Escolha outro.",
        )

    funcionario = modelo_funcionario(**dados)
    db.add(funcionario)
    try:
        db.flush()  # Garante que funcionario.id existe

        # P1 posse: quem cadastra recebe o código UMA vez (resposta da
        # criação) e o entrega ao funcionário; só o hash fica no banco.
        codigo = gerar_codigo_primeiro_acesso()
        filial_origem = (
            db.get(Filial, dados.get("filial_id")) if dados.get("filial_id") else None
        )
        usuario = Usuario(
            nome=dados.get("nome"),
            login=login,
            senha_hash=None,  # Primeiro acesso: senha será definida no login
            primeiro_acesso=True,  # Flag para pedir senha no primeiro login
            codigo_primeiro_acesso_hash=hash_password(
                normalizar_codigo_primeiro_acesso(codigo)
            ),
            codigo_primeiro_acesso_expira_em=datetime.now(UTC) + timedelta(days=7),
            nivel_acesso="operador",
            funcionario_id=funcionario.id,
            filial_id=dados.get("filial_id"),
            empresa_id=(
                filial_origem.empresa_id
                if filial_origem is not None
                else tenants.empresa_id_do_tenant(db)
            ),
            email=dados.get("email"),
        )
        db.add(usuario)
        db.flush()
        # Link reverso (Funcionario.usuario_id) — mantém as duas pontas coerentes
        # e evita `Funcionario.usuario` sempre nulo.
        funcionario.usuario_id = usuario.id
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Dados duplicados: já existe um registro com esses valores.",
        ) from exc
    db.refresh(funcionario)
    # Atributo transitório (não é coluna): a rota de criação o expõe uma vez
    # na resposta para a gerência entregar ao funcionário.
    funcionario.codigo_primeiro_acesso = codigo  # type: ignore[attr-defined]
    return funcionario
