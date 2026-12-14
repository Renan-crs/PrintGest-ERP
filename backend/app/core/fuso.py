"""Fuso horário da unidade para relatórios (agrupamento por dia).

O banco grava instantes em UTC e `data_emissao`/`data_venda` como `Date`
(dia local no ato do registro). "Hoje" e o agrupamento por dia dos
relatórios usam o fuso configurado (`PRINTGEST_FUSO_HORARIO`, padrão
America/Sao_Paulo) — sem conversão, venda noturna caía no dia seguinte.
Sem tzdata no Windows, cai para o offset fixo histórico da zona -3 (o
Brasil não adota horário de verão desde 2019); zonas fora do mapa caem
para UTC.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.config import settings

_OFFSETS_CONHECIDOS = {"America/Sao_Paulo": -3, "UTC": 0}


def fuso_da_unidade():
    nome = (settings.fuso_horario or "America/Sao_Paulo").strip()
    try:
        return ZoneInfo(nome)
    except (ZoneInfoNotFoundError, ValueError):
        horas = _OFFSETS_CONHECIDOS.get(nome, 0)
        return timezone(timedelta(hours=horas))


def agora_local() -> datetime:
    return datetime.now(UTC).astimezone(fuso_da_unidade())


def hoje_local() -> date:
    return agora_local().date()


def data_local(valor: datetime | date) -> date:
    """Dia local do fuso para um instante/dia gravado (Date volta ele mesmo)."""
    if isinstance(valor, datetime):
        if valor.tzinfo is None:
            valor = valor.replace(tzinfo=UTC)
        return valor.astimezone(fuso_da_unidade()).date()
    return valor
