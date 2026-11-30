"""Central Digital de Documentos (SINDESEI-DF): API em Flask.

Rodar na raiz do repositório:  flask --app backend.app run
"""
import datetime as dt
import logging
from pathlib import Path
from urllib.parse import urlsplit

import click
from flask import Flask, request, send_from_directory, session
from flask.json.provider import DefaultJSONProvider
from werkzeug.exceptions import HTTPException

from . import config, db
from .routes import acesso, admin, assistente, auth, documentos
from .utils import ApiError, resposta_erro


class JSONProvider(DefaultJSONProvider):
    ensure_ascii = False

    @staticmethod
    def default(o):
        if isinstance(o, (dt.date, dt.datetime)):
            return o.isoformat()
        return DefaultJSONProvider.default(o)


def create_app(extra=None):
    app = Flask(__name__, static_folder=None)
    app.config.update(config.carregar())
    app.config.update(extra or {})
    if len(app.config.get("SECRET_KEY") or "") < 32:
        raise RuntimeError("Defina SECRET_KEY com pelo menos 32 caracteres (veja .env.example).")
    app.json = JSONProvider(app)
    db.init_app(app)

    prefixo = app.config["API_PREFIX"]
    for modulo in (auth, documentos, admin, acesso, assistente):
        app.register_blueprint(modulo.bp, url_prefix=(prefixo + (modulo.bp.url_prefix or "")) or None)

    @app.before_request
    def barrar_outra_origem():
        # Proteção contra CSRF (junto com o cookie SameSite=Lax).
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return None
        origem = request.headers.get("Origin")
        if origem and urlsplit(origem).netloc != request.host and origem not in app.config["ORIGENS"]:
            return resposta_erro(403, "Origem não permitida.")
        if request.headers.get("Sec-Fetch-Site") == "cross-site" and origem not in app.config["ORIGENS"]:
            return resposta_erro(403, "Origem não permitida.")
        return None

    @app.after_request
    def cabecalhos(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        if request.path.startswith(prefixo + "/"):
            resp.headers["Cache-Control"] = "no-store"
        origem = request.headers.get("Origin")
        if origem in app.config["ORIGENS"]:
            resp.headers["Access-Control-Allow-Origin"] = origem
            resp.headers["Access-Control-Allow-Credentials"] = "true"
            resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
            resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
            resp.headers.add("Vary", "Origin")
        return resp

    @app.errorhandler(ApiError)
    def erro_api(e):
        db.desfazer()
        return resposta_erro(e.status, e.mensagem, e.campos)

    @app.errorhandler(HTTPException)
    def erro_http(e):
        db.desfazer()
        mensagens = {404: "Recurso não encontrado.", 405: "Método não permitido.",
                     413: "Arquivo acima do limite permitido.", 400: "Requisição inválida."}
        return resposta_erro(e.code, mensagens.get(e.code, "Não foi possível processar a requisição."))

    @app.errorhandler(Exception)
    def erro_geral(e):
        db.desfazer()
        estado = getattr(e, "sqlstate", None) or ""
        if estado == "23505":
            return resposta_erro(409, "Já existe um registro com esses dados.")
        if estado == "23503":
            return resposta_erro(409, "A operação depende de um registro inexistente ou em uso.")
        if estado.startswith(("22", "23")):
            return resposta_erro(400, "Dados inválidos.")
        logging.getLogger("sindesei").exception("Erro não tratado")
        if estado.startswith("08") or type(e).__name__ == "OperationalError":
            return resposta_erro(503, "Serviço temporariamente indisponível.")
        return resposta_erro(500, "Erro interno. Tente novamente.")

    frontend = app.config.get("FRONTEND_DIR")
    if frontend:
        @app.get("/")
        @app.get("/<path:caminho>")
        def front(caminho="index.html"):
            return send_from_directory(frontend, caminho)

    @app.cli.command("criar-admin")
    @click.option("--nome", prompt=True)
    @click.option("--email", prompt=True)
    @click.password_option("--senha", prompt="Senha")
    def criar_admin(nome, email, senha):
        """Cria o primeiro administrador."""
        from .services import seguranca
        seguranca.validar_senha(senha)
        perfil = db.um("SELECT id FROM perfis_acesso WHERE codigo = 'administrador'")
        if not perfil:
            raise click.ClickException("Rode database/seed.sql antes.")
        db.executar(
            "INSERT INTO usuarios (nome, email, perfil_id, senha_hash) "
            "VALUES (%(n)s, %(e)s, %(p)s, %(s)s)",
            {"n": nome.strip(), "e": email.strip().lower(), "p": perfil["id"],
             "s": seguranca.gerar_hash(senha)})
        db.confirmar()
        click.echo("Administrador criado.")

    registrar_comandos(app)
    return app


def registrar_comandos(app):
    @app.cli.command("testar-ia")
    def testar_ia():
        """Confere a chave e o modelo com uma pergunta mínima (consome poucos tokens)."""
        from .services import ia
        if not ia.ativa():
            raise click.ClickException("ANTHROPIC_API_KEY está vazia no .env (assistente desligado).")
        try:
            r = ia.perguntar("Responda em português.", [{"role": "user", "content": "Escreva um resumo de: ok."}],
                             ia.ESQUEMA_RESUMO)
        except ApiError as e:
            raise click.ClickException(f"{e.mensagem} Veja o erro acima.")
        click.echo(f"IA funcionando. Resposta: {r['resumo']}")

    @app.cli.command("atualizar-banco")
    def atualizar_banco():
        """Aplica as mudanças de banco desta versão (pode repetir)."""
        pasta = Path(__file__).resolve().parent.parent / "database" / "migrations"
        sql = (pasta / "003_limite_de_tentativas.sql").read_text(encoding="utf-8")
        with db.transacao_propria() as c:
            c.autocommit = True  # o arquivo já abre e fecha a própria transação
            c.execute(sql)
        click.echo("Banco atualizado.")

    @app.cli.command("testar-email")
    @click.argument("destino")
    def testar_email(destino):
        """Envia um e-mail de teste com os dados SMTP do .env."""
        from .services import email as correio
        if not app.config["SMTP_HOST"]:
            raise click.ClickException("SMTP_HOST está vazio no .env.")
        try:
            correio.enviar_mensagem(app.config, destino, "Teste de e-mail - SINDESEI-DF",
                                    "Se você recebeu esta mensagem, o envio de e-mail está funcionando.")
        except Exception as e:
            raise click.ClickException(f"Não foi possível enviar: {type(e).__name__}: {e}")
        click.echo("O servidor SMTP aceitou a mensagem. Confira a caixa de entrada e o spam.")

    @app.cli.command("testar-antivirus")
    def testar_antivirus():
        """Confere se o ClamAV responde e detecta o arquivo de teste EICAR."""
        from .services import antivirus
        host, porta = app.config["CLAMAV_HOST"], app.config["CLAMAV_PORT"]
        if not host:
            raise click.ClickException("CLAMAV_HOST está vazio no .env (antivírus desligado).")
        # EICAR: texto inofensivo e padronizado para testar antivírus. Fica em duas partes
        # para o antivírus do computador não bloquear este arquivo de código.
        eicar = (r"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR" + r"-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*").encode()
        try:
            limpo = antivirus.consultar(b"arquivo limpo", host, porta)
            teste = antivirus.consultar(eicar, host, porta)
        except OSError as e:
            raise click.ClickException(f"Não foi possível falar com o ClamAV em {host}:{porta}: {e}")
        if not (limpo.endswith(" OK") and teste.endswith(" FOUND")):
            raise click.ClickException(f"Resposta inesperada. Limpo: {limpo!r}. Teste: {teste!r}")
        click.echo("Antivírus funcionando: aceitou o arquivo limpo e detectou o arquivo de teste.")
