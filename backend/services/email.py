"""Envio dos links de convite e de redefinição de senha."""
import hashlib
import logging
import secrets
import smtplib
import ssl
import threading
from email.message import EmailMessage

from flask import current_app

from .. import db

log = logging.getLogger("sindesei")


def criar_link_senha(usuario_id, destino, tipo):
    """Cria o token (só o hash vai para o banco) e envia o link depois do commit."""
    token = secrets.token_urlsafe(32)
    minutos = 30 if tipo == "redefinicao" else 3 * 24 * 60
    db.executar("UPDATE tokens_redefinicao_senha SET usado_em = CURRENT_TIMESTAMP "
                "WHERE usuario_id = %(u)s AND usado_em IS NULL", {"u": usuario_id})
    db.executar(
        "INSERT INTO tokens_redefinicao_senha (usuario_id, token_hash, tipo, expira_em) VALUES "
        "(%(u)s, %(h)s, %(t)s, CURRENT_TIMESTAMP + make_interval(mins => %(m)s::int))",
        {"u": usuario_id, "h": hash_token(token), "t": tipo, "m": minutos})
    cfg = dict(current_app.config)
    link = cfg["APP_URL"] + cfg["LINK_SENHA"].format(token=token)
    # Em segundo plano, para o tempo de resposta não revelar se o e-mail existe.
    db.depois_do_commit(lambda: threading.Thread(
        target=_enviar, args=(cfg, destino, tipo, link), daemon=True).start())


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _enviar(cfg, destino, tipo, link):
    if not cfg["SMTP_HOST"]:
        if cfg["LOG_LINKS_SENHA"]:
            log.warning("[DESENVOLVIMENTO] link de %s para %s: %s", tipo, destino, link)
        else:
            log.error("SMTP não configurado: e-mail de %s não foi enviado.", tipo)
        return
    assunto = ("Convite de acesso" if tipo == "convite" else "Redefinição de senha") + " - SINDESEI-DF"
    try:
        enviar_mensagem(cfg, destino, assunto,
                        f"Defina sua senha pelo link abaixo:\n\n{link}\n\nSe não esperava este e-mail, ignore-o.")
    except Exception:
        log.exception("Falha ao enviar e-mail")


def enviar_mensagem(cfg, destino, assunto, corpo):
    """Entrega pelo SMTP configurado; quem chama trata o erro."""
    msg = EmailMessage()
    msg["From"] = cfg["SMTP_FROM"] or cfg["SMTP_USER"]
    msg["To"] = destino
    msg["Subject"] = assunto
    msg.set_content(corpo)
    with smtplib.SMTP(cfg["SMTP_HOST"], cfg["SMTP_PORT"], timeout=15) as smtp:
        smtp.starttls(context=ssl.create_default_context())  # confere o certificado do servidor
        if cfg["SMTP_USER"]:
            smtp.login(cfg["SMTP_USER"], cfg["SMTP_PASSWORD"])
        smtp.send_message(msg)
