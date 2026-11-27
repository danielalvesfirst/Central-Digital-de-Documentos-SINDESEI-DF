"""Login, senha e conta própria."""
import secrets

from flask import Blueprint, current_app, request, send_file, session

from .. import db
from ..services import antivirus, arquivos
from ..services import email as correio
from ..services import seguranca as seg
from ..utils import ApiError, corpo_json, email, texto

bp = Blueprint("auth", __name__)


def perfil_proprio(usuario_id):
    u = db.um(
        "SELECT u.id, u.nome, u.email, u.cpf, u.telefone, u.cargo, d.nome AS departamento, "
        'p.nome AS "nivelAcesso", u.foto_storage_key FROM usuarios u LEFT JOIN departamentos d ON d.id = u.departamento_id '
        "JOIN perfis_acesso p ON p.id = u.perfil_id WHERE u.id = %(id)s", {"id": usuario_id})
    u["cpf"] = mascarar_cpf(u["cpf"])
    chave = u.pop("foto_storage_key")
    u["fotoUrl"] = f"{current_app.config['API_PREFIX']}/me/foto?v={chave[-8:]}" if chave else None
    u["permissoes"] = [r["codigo"] for r in db.todos(
        "SELECT pe.codigo FROM usuarios u JOIN perfil_permissoes pp ON pp.perfil_id = u.perfil_id "
        "JOIN permissoes pe ON pe.id = pp.permissao_id WHERE u.id = %(id)s ORDER BY 1", {"id": usuario_id})]
    return u


def mascarar_cpf(cpf):
    return f"***.{cpf[3:6]}.***-**" if cpf else None


@bp.post("/auth/login")
def login():
    dados = corpo_json()
    endereco = email(dados)
    senha = dados.get("senha")
    if not isinstance(senha, str) or len(senha) > 128:
        raise ApiError(401, "E-mail ou senha inválidos.")
    chave = ("login", request.remote_addr, endereco)
    seg.limitar(chave)
    u = db.um("SELECT id, nome, senha_hash FROM usuarios WHERE lower(email) = %(e)s AND ativo",
              {"e": endereco})
    if not seg.conferir_senha(u and u["senha_hash"], senha):
        raise ApiError(401, "E-mail ou senha inválidos.")
    seg.liberar(chave)
    seg.iniciar_sessao(u["id"], u["senha_hash"])
    db.executar("UPDATE usuarios SET ultimo_login_em = CURRENT_TIMESTAMP WHERE id = %(id)s", {"id": u["id"]})
    seg.auditar("login", "usuario", u["id"], u["nome"], usuario=u)
    return perfil_proprio(u["id"])


@bp.post("/auth/logout")
def logout():
    session.clear()
    return "", 204


@bp.post("/auth/recuperar")
def recuperar():
    endereco = email(corpo_json())
    seg.limitar(("recuperar", request.remote_addr), maximo=5)
    u = db.um("SELECT id, email, senha_hash FROM usuarios WHERE lower(email) = %(e)s AND ativo",
              {"e": endereco})
    if u:
        correio.criar_link_senha(u["id"], u["email"], "redefinicao" if u["senha_hash"] else "convite")
    return "", 204  # sempre 204: não revela se o e-mail existe


@bp.post("/auth/redefinir")
def redefinir():
    """Serve para redefinição e para o primeiro acesso (convite)."""
    dados = corpo_json()
    token = texto(dados, "token", 200)
    senha = seg.validar_senha(dados.get("senha"))
    linha = db.um(
        "UPDATE tokens_redefinicao_senha t SET usado_em = CURRENT_TIMESTAMP FROM usuarios u "
        "WHERE t.token_hash = %(h)s AND t.usado_em IS NULL AND t.expira_em > CURRENT_TIMESTAMP "
        "AND u.id = t.usuario_id AND u.ativo RETURNING u.id, u.nome", {"h": correio.hash_token(token)})
    if not linha:
        raise ApiError(400, "Link inválido ou expirado.")
    db.executar("UPDATE usuarios SET senha_hash = %(s)s, email_verificado_em = COALESCE(email_verificado_em, "
                "CURRENT_TIMESTAMP), atualizado_em = CURRENT_TIMESTAMP WHERE id = %(id)s",
                {"s": seg.gerar_hash(senha), "id": linha["id"]})
    seg.auditar("usuario.senha", "usuario", linha["id"], linha["nome"], usuario=linha)
    return "", 204


@bp.get("/me")
@seg.exigir()
def eu():
    return perfil_proprio(seg.usuario_atual()["id"])


@bp.patch("/me")
@seg.exigir()
def atualizar_eu():
    # Só o telefone: nome, e-mail, cargo e perfil são administrados.
    telefone = texto(corpo_json(), "telefone", 30, obrigatorio=False)
    uid = seg.usuario_atual()["id"]
    db.executar("UPDATE usuarios SET telefone = %(t)s, atualizado_em = CURRENT_TIMESTAMP WHERE id = %(id)s",
                {"t": telefone or None, "id": uid})
    return perfil_proprio(uid)


@bp.post("/me/senha")
@seg.exigir()
def trocar_senha():
    dados = corpo_json()
    u = seg.usuario_atual()
    seg.limitar(("senha", u["id"]))
    atual = dados.get("senhaAtual")
    if not isinstance(atual, str) or not seg.conferir_senha(u["senha_hash"], atual):
        raise ApiError(400, "Senha atual incorreta.", {"senhaAtual": "Senha atual incorreta."})
    novo = seg.gerar_hash(seg.validar_senha(dados.get("novaSenha"), "novaSenha"))
    db.executar("UPDATE usuarios SET senha_hash = %(s)s, atualizado_em = CURRENT_TIMESTAMP WHERE id = %(id)s",
                {"s": novo, "id": u["id"]})
    seg.auditar("usuario.senha", "usuario", u["id"], u["nome"])
    seg.liberar(("senha", u["id"]))
    seg.iniciar_sessao(u["id"], novo)  # as outras sessões caem
    return "", 204


_FOTOS = {"png": (b"\x89PNG\r\n\x1a\n", "image/png"), "jpg": (b"\xff\xd8\xff", "image/jpeg")}
MAX_FOTO = 5 * 1024 * 1024


@bp.post("/me/foto")
@seg.exigir()
def enviar_foto():
    envio = request.files.get("foto")
    if not envio or not envio.filename:
        raise ApiError(400, "Envie uma imagem.", {"foto": "Envie uma imagem."})
    conteudo = envio.stream.read(MAX_FOTO + 1)
    if len(conteudo) > MAX_FOTO:
        raise ApiError(413, "A foto passa do limite de 5 MB.")
    tipo = next((t for t, (assinatura, _) in _FOTOS.items() if conteudo.startswith(assinatura)), None)
    if not tipo:
        raise ApiError(400, "Use uma imagem PNG ou JPG.", {"foto": "Use uma imagem PNG ou JPG."})
    antivirus.verificar(conteudo, "foto")
    u = seg.usuario_atual()
    chave = "foto-" + secrets.token_hex(20)
    destino = arquivos.caminho(chave)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(conteudo)
    db.se_desfizer(lambda: destino.unlink(missing_ok=True))
    antiga = db.um("SELECT foto_storage_key FROM usuarios WHERE id = %(id)s", {"id": u["id"]})["foto_storage_key"]
    db.executar("UPDATE usuarios SET foto_storage_key = %(k)s, atualizado_em = CURRENT_TIMESTAMP WHERE id = %(id)s",
                {"k": chave, "id": u["id"]})
    if antiga:
        db.depois_do_commit(lambda: arquivos.caminho(antiga).unlink(missing_ok=True))
    return {"fotoUrl": perfil_proprio(u["id"])["fotoUrl"]}


@bp.get("/me/foto")
@seg.exigir()
def ver_foto():
    chave = db.um("SELECT foto_storage_key FROM usuarios WHERE id = %(id)s",
                  {"id": seg.usuario_atual()["id"]})["foto_storage_key"]
    if not chave or not arquivos.caminho(chave).is_file():
        raise ApiError(404, "Sem foto de perfil.")
    conteudo = arquivos.caminho(chave).read_bytes()[:8]
    tipo = "image/png" if conteudo.startswith(_FOTOS["png"][0]) else "image/jpeg"
    resp = send_file(arquivos.caminho(chave), mimetype=tipo, max_age=0)
    resp.headers["Content-Security-Policy"] = "sandbox"
    return resp
