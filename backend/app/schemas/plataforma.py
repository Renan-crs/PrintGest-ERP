"""Schemas de filiais, estações, outbox, diagnóstico e backup (PRD v3.3)."""

from datetime import datetime
from uuid import uuid4

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

# ------------------------------------------------------------------ filiais


class FilialOut(ORMModel):
    id: int
    empresa_id: int
    nome: str
    cnpj: str | None = None
    instalacao_id: str | None = None
    papel: str | None = None
    ativa: bool
    criada_em: datetime | None = None
    # Tipo de estabelecimento (Receita) — conceito INDEPENDENTE de `papel`,
    # que é o papel da instalação (servidor matriz/filial).
    tipo_estabelecimento: str | None = None
    fonte_tipo_estabelecimento: str | None = None


class FilialUpdate(BaseModel):
    nome: str | None = Field(default=None, min_length=1, max_length=120)
    ativa: bool | None = None
    instalacao_id: str | None = Field(default=None, max_length=40)
    papel: str | None = Field(default=None, max_length=10)


# ----------------------------------------------------------------- estações


class EstacaoOut(ORMModel):
    id: int
    filial_id: int
    nome: str
    fingerprint: str
    ultimo_acesso: datetime
    criado_em: datetime
    ativa: bool = True
    dias_inativa: int = 0


class EstacaoRegistrarIn(BaseModel):
    nome: str = Field(min_length=1, max_length=120)
    fingerprint: str = Field(min_length=8, max_length=64)


class EstacaoResumo(BaseModel):
    total: int
    limite: int
    vagas: int
    estacoes: list[EstacaoOut] = Field(default_factory=list)


# ------------------------------------------------------------------- outbox


class EventoSyncOut(ORMModel):
    id: int
    uuid: str
    filial_id: int
    entidade: str
    entidade_id: int | None = None
    operacao: str
    seq: int
    criado_em: datetime
    enviado_em: datetime | None = None
    # AUD-05 (RF-SY-08): metadados completos do evento.
    schema_version: int = 1
    tentativas: int = 0
    status: str = "pendente"
    ultimo_erro: str | None = None
    proxima_tentativa_em: datetime | None = None
    correlation_id: str | None = None


class SyncDeadLetterOut(ORMModel):
    """Item da DLQ (AUD-05) — payload já filtrado, sem segredos."""

    id: int
    evento_uuid: str
    filial_id: int
    seq: int
    entidade: str
    entidade_id: int | None = None
    operacao: str
    payload: dict | None = None
    schema_version: int = 1
    correlation_id: str | None = None
    classificacao: str
    motivo: str
    tentativas: int = 0
    status: str = "pendente"
    evento_criado_em: datetime | None = None
    movido_em: datetime
    reprocessado_em: datetime | None = None
    reprocessado_por: int | None = None


class SyncReplayIn(BaseModel):
    seq_inicio: int = Field(ge=1)
    seq_fim: int = Field(ge=1)


class EventoSyncIn(BaseModel):
    entidade: str = Field(min_length=1, max_length=60)
    entidade_id: int | None = None
    operacao: str = Field(min_length=1, max_length=20)
    payload: dict = Field(default_factory=dict)
    uuid: str = Field(default_factory=lambda: str(uuid4()))


# -------------------------------------------------------------- diagnóstico


class LicencaEventoOut(ORMModel):
    id: int
    em: datetime
    tipo: str
    estado_anterior: str | None = None
    estado_novo: str | None = None
    codigo_erro: str | None = None
    correlation_id: str | None = None
    detalhe: dict | None = None


class ServidorDiagnosticoOut(BaseModel):
    """Máquina que hospeda o Local API Service (sem segredos)."""

    hostname: str | None = None
    lan_ip: str | None = None
    host: str | None = None
    porta: int | None = None
    tls_habilitado: bool = False
    tls_pin: str | None = None
    # PEM do certificado público (não é segredo): permite exportar o .crt
    # para instalar estações. A chave privada nunca sai do servidor.
    tls_certificado: str | None = None
    versao: str | None = None
    empresa_cnpj: str | None = None
    banco_host: str | None = None


class DiscoOut(BaseModel):
    total_bytes: int | None = None
    livre_bytes: int | None = None
    percentual_livre: float | None = None
    # ok | alerta (<=20% ou <10GB) | critico (<=10% ou <5GB) |
    # bloqueio (<2GB) | desconhecido
    nivel: str = "desconhecido"


class SyncResumoOut(BaseModel):
    """Resumo do sync no diagnóstico (AUD-05) — só agregados."""

    pendentes: int = 0
    # Pendentes só esperando a internet voltar (não é DLQ nem erro do evento).
    aguardando_conexao: int = 0
    dlq: int = 0
    cursor_seq: int = 0
    ultimo_seq_emitido: int = 0
    lacuna_inicio: int | None = None
    lacuna_fim: int | None = None
    ultimo_erro: str | None = None
    ultimo_envio: datetime | None = None


class DiagnosticoOut(BaseModel):
    estado: str
    modo_leitura: bool
    plano: str | None = None
    status_servidor: str | None = None
    estado_vinculo: str | None = None
    token_exp: datetime | None = None
    grace_deadline: datetime | None = None
    proxima_renovacao: datetime | None = None
    ultima_renovacao_ok: datetime | None = None
    ultima_tentativa_em: datetime | None = None
    falhas_seguidas: int = 0
    rebinds_restantes: int | None = None
    vagas_livres: int | None = None
    max_estacoes: int | None = None
    max_filiais: int | None = None
    modulos_habilitados: list[str] = Field(default_factory=list)
    instalacao_id: str | None = None
    instalacao_nome: str | None = None
    papel: str | None = None
    licenca_id: str | None = None
    diferenca_relogio_segundos: int | None = None
    versao: str
    servidor: ServidorDiagnosticoOut | None = None
    correlation_ids: list[str] = Field(default_factory=list)
    eventos: list[LicencaEventoOut] = Field(default_factory=list)
    # AUD-04: alerta de backup (RF-BK-14) e disco (RF-DB-06..10), sem segredo.
    alerta_backup: str = "critico"
    idade_ultimo_backup_horas: float | None = None
    disco: DiscoOut | None = None
    # AUD-05: pendentes/DLQ/cursor/lacuna do sync (sem payload).
    sync: SyncResumoOut | None = None
    # Nunca preenchido com valor real (RF-DG-02 / RF-SG-04).
    segredos_mascarados: bool = True


# ------------------------------------------------------------------- backup


class BackupConfigOut(ORMModel):
    id: int | None = None
    filial_id: int | None = None
    horario: str = "02:00"
    retencao_dias: int = 14
    destino: str | None = None
    neon_espelho: bool = False
    ultimo_backup_em: datetime | None = None
    ultimo_backup_ok: bool | None = None
    ultimo_backup_tamanho: int | None = None
    ultimo_envio_neon_em: datetime | None = None
    ultimo_envio_neon_ok: bool | None = None
    # AUD-04: status/alertas (RF-BK-14) e disco do destino (RF-DB-06..10)
    ultimo_backup_valido_em: datetime | None = None
    idade_ultimo_backup_horas: float | None = None
    alerta_backup: str = "critico"  # ok | alerta (>24h) | critico (>72h/nunca)
    disco: DiscoOut | None = None


class BackupConfigIn(BaseModel):
    horario: str | None = Field(default=None, max_length=5)
    retencao_dias: int | None = Field(default=None, ge=1, le=365)
    destino: str | None = Field(default=None, max_length=500)
    neon_espelho: bool | None = None


class BackupResultado(BaseModel):
    ok: bool
    caminho: str | None = None
    tamanho: int | None = None
    mensagem: str
    executado_em: datetime
    aviso: str | None = None
    contingencia: bool = False
    validado: bool = False


class SyncConfigIn(BaseModel):
    url: str | None = Field(default=None, max_length=1000)


class SyncConfigOut(BaseModel):
    filial_id: int
    configurado: bool
    url_mascarada: str | None = None


class SyncStatusOut(BaseModel):
    ultimo_envio: datetime | None = None
    pendentes: int
    configurado: bool
    intervalo_segundos: int
    ultima_verificacao: datetime | None = None
    # AUD-05: DLQ, cursor e lacuna (agregado, sem payload).
    dlq: int = 0
    cursor_seq: int = 0
    ultimo_seq_emitido: int = 0
    lacuna_inicio: int | None = None
    lacuna_fim: int | None = None
    ultimo_erro: str | None = None


class TermoBackupIn(BaseModel):
    aceito: bool
    versao: str = Field(default="1.0", max_length=20)


class TermoBackupOut(ORMModel):
    id: int | None = None
    filial_id: int | None = None
    versao: str
    aceito: bool
    aceito_em: datetime | None = None
    usuario_id: int | None = None
