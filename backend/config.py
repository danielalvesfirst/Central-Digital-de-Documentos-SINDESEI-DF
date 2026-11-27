"""Configuração lida de variáveis de ambiente (e de um .env, se existir)."""
import datetime as dt
import os
from pathlib import Path

from dotenv import load_dotenv


def carregar():
    load_dotenv()
    env = os.environ.get
    return {
        "SECRET_KEY": env("SECRET_KEY", ""),
        "DATABASE_URL": env("DATABASE_URL", "postgresql://localhost/sindesei_documentos"),
        "API_PREFIX": env("API_PREFIX", "/api").rstrip("/"),
        "STORAGE_DIR": str(Path(env("STORAGE_DIR", "storage")).resolve()),
        "FRONTEND_DIR": str(Path(env("FRONTEND_DIR")).resolve()) if env("FRONTEND_DIR") else None,
        "ORIGENS": [o.strip().rstrip("/") for o in env("ORIGENS_PERMITIDAS", "").split(",") if o.strip()],
        "APP_URL": env("APP_URL", "http://localhost:5000").rstrip("/"),
        "LINK_SENHA": env("LINK_SENHA", "/senhanova.html?token={token}"),
        "SMTP_HOST": env("SMTP_HOST", ""),
        "SMTP_PORT": int(env("SMTP_PORT", "587")),
        "SMTP_USER": env("SMTP_USER", ""),
        "SMTP_PASSWORD": env("SMTP_PASSWORD", ""),
        "SMTP_FROM": env("SMTP_FROM", ""),
        # Só para desenvolvimento: escreve o link de senha no log quando não há SMTP.
        "LOG_LINKS_SENHA": env("LOG_LINKS_SENHA", "0") == "1",
        # Antivírus (ClamAV). Vazio = desligado.
        "CLAMAV_HOST": env("CLAMAV_HOST", "").strip(),
        "CLAMAV_PORT": int(env("CLAMAV_PORT") or "3310"),
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": env("COOKIE_SECURE", "1") == "1",
        "PERMANENT_SESSION_LIFETIME": dt.timedelta(hours=int(env("SESSAO_HORAS", "8"))),
        # Teto da requisição: 25 MB do arquivo + folga para os demais campos.
        "MAX_CONTENT_LENGTH": 26 * 1024 * 1024,
    }
