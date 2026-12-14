"""TLS do cliente desktop — D-LAN-02, Opção A (RF-LAN-02/03).

O instalador da estação entrega:

- ``PRINTGEST_TLS=true`` — habilita HTTPS;
- ``PRINTGEST_TLS_CERT`` — caminho do certificado público do servidor;
- ``PRINTGEST_TLS_PIN`` — SHA-256 do DER do certificado (opcional, mas
  recomendado: detecta substituição do arquivo entregue).

A validação é **fail-closed**: sem `verify=False` em nenhum caminho. Se o
certificado informado não existir ou o pin divergir, a configuração é recusada
e a conexão não é tentada — o erro aparece na tela como problema de certificado.
"""

from __future__ import annotations

import hashlib
import os
import re
import ssl
from pathlib import Path

_LIGADO = {"1", "true", "yes", "on", "sim"}
_PIN = re.compile(r"^[0-9a-f]{64}$")
_MARCADORES_TLS = ("ssl", "tls", "certificate", "certificado", "cipher", "handshake")


def habilitado() -> bool:
    """`True` quando a instalação foi configurada para HTTPS na LAN."""
    return os.environ.get("PRINTGEST_TLS", "").strip().lower() in _LIGADO


def esquema() -> str:
    """Prefixo usado quando o endereço não traz esquema explícito."""
    return "https" if habilitado() else "http"


def eh_erro_tls(mensagem: str) -> bool:
    """Reconhece falha de certificado/handshake para mensagem acionável."""
    texto = str(mensagem).lower()
    return any(marcador in texto for marcador in _MARCADORES_TLS)


# Cliente falando um protocolo e o servidor respondendo no outro (HTTP puro
# onde se esperava TLS, ou o inverso): NÃO é problema de certificado/PIN, é
# versão desencontrada entre estação e daemon — a mensagem precisa dizer isso
# em vez de mostrar o `[SSL: WRONG_VERSION_NUMBER]` cru do OpenSSL.
_MARCADORES_PROTOCOLO = (
    "wrong_version_number",
    "wrong version number",
    "eof occurred in violation",
    "unexpected eof",
    # Direção inversa (cliente HTTP puro contra servidor HTTPS): o uvicorn
    # fecha a conexão no meio do handshake e o httpcore resume assim.
    "server disconnected without sending a response",
)


def eh_erro_protocolo_tls(mensagem: str) -> bool:
    """`True` quando estação e servidor discordam entre HTTP e HTTPS/TLS."""
    texto = str(mensagem).lower()
    return any(marcador in texto for marcador in _MARCADORES_PROTOCOLO)


MENSAGEM_PROTOCOLO = (
    "O servidor respondeu em um protocolo diferente do esperado "
    "(HTTP x HTTPS/TLS). Atualize o Local API Service do servidor e esta "
    "estação para a mesma versão e tente novamente."
)


def mensagem_erro_protocolo(*, estacao: bool) -> str:
    """Texto do desencontro HTTP x HTTPS, conforme a configuração DESTA ponta.

    Estação falando HTTP puro (TLS não configurado na instalação) contra
    servidor HTTPS-only recebe o mesmo resíduo de protocolo de uma estação
    desatualizada — mas a correção é outra: reinstalar a estação marcando
    "Conexão HTTPS/TLS" com certificado público + PIN completos do servidor
    (Configurações ▸ Diagnóstico no servidor), não "atualizar versões".
    """
    if estacao and not habilitado():
        return (
            "Esta estação está falando HTTP (sem TLS), mas o servidor "
            "respondeu em outro protocolo (HTTPS/TLS). Reinstale o instalador "
            "da ESTAÇÃO com 'Conexão HTTPS/TLS com o servidor' marcada, "
            "informando o certificado público (.crt) e o PIN SHA-256 completo "
            "do servidor (no servidor: Configurações ▸ Diagnóstico ▸ "
            "'Exportar certificado' e 'Copiar PIN')."
        )
    return MENSAGEM_PROTOCOLO


def contexto() -> ssl.SSLContext | None:
    """Contexto que confia somente no certificado entregue pela instalação.

    Devolve `None` quando TLS está desligado (desenvolvimento/CI). Em produção,
    qualquer inconsistência na configuração levanta exceção — nunca um contexto
    permissivo.
    """
    if not habilitado():
        return None

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED

    pin = os.environ.get("PRINTGEST_TLS_PIN", "").strip().lower()
    if pin and not _PIN.match(pin):
        raise ValueError("PIN do certificado inválido (esperados 64 hexadecimais).")

    caminho = os.environ.get("PRINTGEST_TLS_CERT", "").strip()
    if caminho:
        arquivo = Path(caminho)
        if not arquivo.is_file():
            raise FileNotFoundError("Certificado do servidor não encontrado.")
        pem = arquivo.read_text(encoding="ascii", errors="ignore")
        if pin:
            derivado = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()
            if derivado != pin:
                raise ValueError("PIN do certificado do servidor divergente.")
        # Confia SOMENTE neste certificado: é o pinning efetivo da instalação.
        ctx.load_verify_locations(cafile=caminho)
    else:
        # Sem certificado entregue, usa CAs do sistema — nunca desliga a checagem.
        ctx.load_default_certs()
    return ctx
