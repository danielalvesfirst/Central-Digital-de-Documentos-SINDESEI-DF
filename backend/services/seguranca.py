"""Senhas, sessão, permissões, auditoria e limite de tentativas."""
import hashlib
import json
from functools import wraps

from flask import g, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from .. import db
from ..utils import ApiError, invalido

# Usado quando o e-mail não existe, para o tempo de resposta não revelar isso.
_HASH_FALSO = generate_password_hash("senha-inexistente")


def gerar_hash(senha):
    return generate_password_hash(senha)  # scrypt


def conferir_senha(senha_hash, senha):
    return check_password_hash(senha_hash or _HASH_FALSO, senha) and bool(senha_hash)


def validar_senha(senha, campo="senha"):
    if not isinstance(senha, str) or not 8 <= len(senha) <= 128:
        invalido(campo, "A senha deve ter de 8 a 128 caracteres.")
    if not any(c.isdigit() for c in senha) or not any(not c.isalnum() for c in senha):
        invalido(campo, "A senha deve ter ao menos um número e um caractere especial.")
    return senha


def _marca(senha_hash):
    # Muda quando a senha muda: sessões antigas deixam de valer.
    return hashlib.sha256(senha_hash.encode()).hexdigest()[:20]


def iniciar_sessao(usuario_id, senha_hash):
    session.clear()
    session.permanent = True
    session["uid"] = usuario_id
    session["m"] = _marca(senha_hash)


def usuario_atual():
    if "usuario" in g:
        return g.usuario
    g.usuario = None
    uid = session.get("uid")
    if uid:
        u = db.um("SELECT id, nome, senha_hash, perfil_id FROM usuarios "
                  "WHERE id = %(id)s AND ativo AND senha_hash IS NOT NULL", {"id": uid})
        if u and _marca(u["senha_hash"]) == session.get("m"):
            u["permissoes"] = {r["codigo"] for r in db.todos(
                "SELECT pe.codigo FROM perfil_permissoes pp "
                "JOIN permissoes pe ON pe.id = pp.permissao_id "
                "JOIN perfis_acesso p ON p.id = pp.perfil_id AND p.ativo "
                "WHERE pp.perfil_id = %(p)s", {"p": u["perfil_id"]})}
            g.usuario = u
        else:
            session.clear()
    return g.usuario


def exigir(*permissoes):
    """Exige login e todas as permissões informadas."""
    def decorador(funcao):
        @wraps(funcao)
        def envolvida(*args, **kwargs):
            u = usuario_atual()
            if not u:
                raise ApiError(401, "Faça login para continuar.")
            if not set(permissoes) <= u["permissoes"]:
                raise ApiError(403, "Você não tem permissão para esta ação.")
            return funcao(*args, **kwargs)
        return envolvida
    return decorador


def exigir_alguma(*permissoes):
    """Exige login e pelo menos uma das permissões informadas."""
    def decorador(funcao):
        @wraps(funcao)
        def envolvida(*args, **kwargs):
            u = usuario_atual()
            if not u:
                raise ApiError(401, "Faça login para continuar.")
            if not set(permissoes) & u["permissoes"]:
                raise ApiError(403, "Você não tem permissão para esta ação.")
            return funcao(*args, **kwargs)
        return envolvida
    return decorador


def auditar(acao, entidade, entidade_id=None, nome=None, detalhes=None, usuario=None):
    usuario = usuario or g.get("usuario")
    db.executar(
        "INSERT INTO auditoria (usuario_id, usuario_nome, documento_id, acao, entidade, "
        "entidade_id, entidade_nome, detalhes, ip, user_agent) VALUES (%(uid)s, %(un)s, %(doc)s, "
        "%(acao)s, %(ent)s, %(eid)s, %(enome)s, %(det)s::jsonb, %(ip)s::inet, %(ua)s)",
        {"uid": usuario and usuario["id"], "un": usuario and usuario["nome"],
         "doc": entidade_id if entidade == "documento" else None,
         "acao": acao, "ent": entidade,
         "eid": None if entidade_id is None else str(entidade_id),
         "enome": nome and nome[:300],
         "det": json.dumps(detalhes or {}, ensure_ascii=False, default=str),
         "ip": request.remote_addr, "ua": request.user_agent.string[:500]})


# Limite de tentativas no banco: vale para todos os processos e sobrevive a reinícios.
# Usa uma transação própria, porque a da requisição é desfeita quando o login falha.
def _marca_chave(chave):
    # Só o hash vai para o banco: não guarda e-mail nem IP.
    return hashlib.sha256(json.dumps(chave).encode()).hexdigest()


def limitar(chave, maximo=5, janela=900):
    k = {"k": _marca_chave(chave), "j": janela}
    with db.transacao_propria() as c:
        # Pedidos simultâneos da mesma chave esperam a vez, para não furar o limite.
        c.execute("SELECT pg_advisory_xact_lock(727002, hashtext(%(k)s))", k)
        c.execute("DELETE FROM app_sindesei.tentativas "
                  "WHERE criada_em < clock_timestamp() - interval '1 day'")
        n = c.execute("SELECT COUNT(*) FROM app_sindesei.tentativas WHERE chave = %(k)s "
                      "AND criada_em > clock_timestamp() - make_interval(secs => %(j)s::int)", k).fetchone()[0]
        if n < maximo:
            c.execute("INSERT INTO app_sindesei.tentativas (chave) VALUES (%(k)s)", k)
    if n >= maximo:
        raise ApiError(429, "Muitas tentativas. Aguarde alguns minutos.")


def liberar(chave):
    with db.transacao_propria() as c:
        c.execute("DELETE FROM app_sindesei.tentativas WHERE chave = %(k)s", {"k": _marca_chave(chave)})


def garantir_gestor():
    """Chamar DEPOIS de uma mudança: impede ficar sem quem gerencie usuários."""
    n = db.um(
        "SELECT COUNT(*) AS n FROM usuarios u JOIN perfis_acesso p ON p.id = u.perfil_id AND p.ativo "
        "JOIN perfil_permissoes pp ON pp.perfil_id = p.id "
        "JOIN permissoes pe ON pe.id = pp.permissao_id AND pe.codigo = 'usuarios:gerenciar' "
        "WHERE u.ativo AND u.senha_hash IS NOT NULL")["n"]
    if n == 0:
        raise ApiError(409, "Precisa restar ao menos um administrador de usuários ativo.")


def travar_gestao():
    """Serializa mudanças de usuários/perfis para a regra acima não falhar em paralelo."""
    db.executar("SELECT pg_advisory_xact_lock(727001)")
