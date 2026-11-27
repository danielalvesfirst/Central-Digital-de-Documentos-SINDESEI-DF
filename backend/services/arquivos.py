"""Armazenamento privado dos arquivos (fora de qualquer pasta pública)."""
import hashlib
import mimetypes
import secrets
from pathlib import Path

from flask import current_app

from .. import db
from ..utils import ApiError, invalido
from . import antivirus

# Início esperado do conteúdo, para recusar arquivo renomeado.
_ASSINATURAS = {
    "pdf": (b"%PDF-",), "png": (b"\x89PNG\r\n\x1a\n",), "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",), "zip": (b"PK",), "docx": (b"PK",), "xlsx": (b"PK",),
    "doc": (b"\xd0\xcf\x11\xe0",), "xls": (b"\xd0\xcf\x11\xe0",),
}


def caminho(chave):
    return Path(current_app.config["STORAGE_DIR"]) / chave


def salvar(documento_id, envio, usuario_id):
    """Valida e grava o arquivo como principal do documento."""
    nome = (envio.filename or "").replace("\\", "/").split("/")[-1]
    nome = "".join(c for c in nome if c.isprintable()).strip()[-255:]
    extensao = nome.rsplit(".", 1)[-1].lower() if "." in nome else ""
    cfg = db.um("SELECT limite_upload_mb, tipos_arquivo FROM configuracoes")
    if extensao not in cfg["tipos_arquivo"]:
        invalido("arquivo", "Tipo de arquivo não permitido.")
    limite = cfg["limite_upload_mb"] * 1024 * 1024
    conteudo = envio.stream.read(limite + 1)
    if len(conteudo) > limite:
        raise ApiError(413, f"O arquivo passa do limite de {cfg['limite_upload_mb']} MB.")
    if not conteudo:
        invalido("arquivo", "Arquivo vazio.")
    if extensao in _ASSINATURAS and not conteudo.startswith(_ASSINATURAS[extensao]):
        invalido("arquivo", "O conteúdo não corresponde à extensão do arquivo.")
    antivirus.verificar(conteudo, "arquivo")

    chave = secrets.token_hex(24)
    destino = caminho(chave)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(conteudo)
    db.se_desfizer(lambda: destino.unlink(missing_ok=True))

    # O novo arquivo substitui o principal anterior.
    remover(documento_id, so_principal=True)
    db.executar(
        "INSERT INTO arquivos_documento (documento_id, nome_original, storage_key, extensao, mime_type, "
        "tamanho_bytes, sha256, principal, enviado_por) VALUES (%(d)s, %(n)s, %(k)s, %(e)s, %(m)s, "
        "%(t)s, %(s)s, TRUE, %(u)s)",
        {"d": documento_id, "n": nome, "k": chave, "e": extensao,
         "m": mimetypes.guess_type(nome)[0] or "application/octet-stream",
         "t": len(conteudo), "s": hashlib.sha256(conteudo).hexdigest(), "u": usuario_id})


def remover(documento_id, so_principal=False):
    """Apaga metadados já; os arquivos físicos só depois do commit."""
    filtro = " AND principal" if so_principal else ""
    params = {"d": documento_id}
    linhas = db.todos("SELECT storage_key FROM arquivos_documento WHERE documento_id = %(d)s" + filtro, params)
    db.executar("DELETE FROM arquivos_documento WHERE documento_id = %(d)s" + filtro, params)
    for linha in linhas:
        alvo = caminho(linha["storage_key"])
        db.depois_do_commit(lambda alvo=alvo: alvo.unlink(missing_ok=True))
