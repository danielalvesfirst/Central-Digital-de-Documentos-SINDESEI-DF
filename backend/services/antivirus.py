"""Verificação dos arquivos enviados pelo ClamAV (clamd), desligada se CLAMAV_HOST estiver vazio."""
import logging
import socket
import struct

from flask import current_app

from ..utils import ApiError

log = logging.getLogger("sindesei")
_INDISPONIVEL = "Não foi possível verificar o arquivo no antivírus. Tente novamente mais tarde."


def consultar(conteudo, host, porta):
    """Envia o conteúdo pelo comando INSTREAM e devolve a resposta do clamd."""
    with socket.create_connection((host, porta), timeout=60) as s:
        s.sendall(b"zINSTREAM\0")
        for i in range(0, len(conteudo), 65536):
            parte = conteudo[i:i + 65536]
            s.sendall(struct.pack(">I", len(parte)) + parte)
        s.sendall(struct.pack(">I", 0))
        resposta = b""
        while not resposta.endswith(b"\0"):
            pedaco = s.recv(4096)
            if not pedaco:
                break
            resposta += pedaco
    return resposta.rstrip(b"\0").decode("utf-8", "replace").strip()


def verificar(conteudo, campo):
    """Recusa arquivo infectado. Com o antivírus ligado e sem resposta, também recusa."""
    host = current_app.config.get("CLAMAV_HOST")
    if not host:
        return
    try:
        resposta = consultar(conteudo, host, current_app.config["CLAMAV_PORT"])
    except OSError:
        log.exception("Antivírus inacessível")
        raise ApiError(503, _INDISPONIVEL)
    if resposta.endswith(" FOUND"):
        log.warning("Antivírus recusou um envio: %s", resposta)
        mensagem = "O arquivo foi recusado pelo antivírus."
        raise ApiError(400, mensagem, {campo: mensagem})
    if not resposta.endswith(" OK"):
        log.error("Resposta inesperada do antivírus: %r", resposta)
        raise ApiError(503, _INDISPONIVEL)
