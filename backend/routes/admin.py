"""Administração: usuários, perfis, categorias, auditoria e configurações."""
import re
import unicodedata

from flask import Blueprint

from .. import db
from ..services import email as correio
from ..services import seguranca as seg
from ..utils import (ApiError, booleano, contem, corpo_json, data, email, filtro, inteiro, invalido,
                     pagina, paginacao, texto)
from .auth import mascarar_cpf

bp = Blueprint("admin", __name__, url_prefix="/admin")

_USUARIO = (
    "SELECT u.id, u.nome, u.email, u.cpf, u.telefone, u.cargo, d.nome AS departamento, "
    'u.perfil_id AS "perfilId", p.nome AS perfil, '
    "CASE WHEN u.ativo THEN 'ativo' ELSE 'bloqueado' END AS situacao, "
    '(u.senha_hash IS NULL) AS "convitePendente", u.ultimo_login_em AS "ultimoAcesso", '
    'u.criado_em AS "criadoEm"')
_DE_USUARIO = (" FROM usuarios u JOIN perfis_acesso p ON p.id = u.perfil_id "
               "LEFT JOIN departamentos d ON d.id = u.departamento_id ")


def _usuario(usuario_id):
    u = db.um(_USUARIO + _DE_USUARIO + "WHERE u.id = %(id)s", {"id": usuario_id})
    if not u:
        raise ApiError(404, "Usuário não encontrado.")
    u["cpf"] = mascarar_cpf(u["cpf"])
    return u


def _atividade(linha):
    linha["recurso"] = {"tipo": linha.pop("entidade"), "id": linha.pop("entidade_id"),
                        "nome": linha.pop("entidade_nome")}
    return linha


_ATIVIDADE = ("SELECT id, criado_em AS quando, usuario_nome AS usuario, acao, entidade, entidade_id, "
              "entidade_nome, detalhes FROM auditoria ")


@bp.get("/resumo")
@seg.exigir_alguma("usuarios:gerenciar", "auditoria:consultar", "configuracoes:administrar",
                   "documentos:permissoes")
def resumo():
    permissoes = seg.usuario_atual()["permissoes"]
    numeros = {"total": 0, "ativos": 0, "bloqueados": 0}
    if "usuarios:gerenciar" in permissoes:
        numeros = db.um("SELECT COUNT(*)::int AS total, COUNT(*) FILTER (WHERE ativo)::int AS ativos, "
                        "COUNT(*) FILTER (WHERE NOT ativo)::int AS bloqueados FROM usuarios")
    recentes = []
    if "auditoria:consultar" in permissoes:
        recentes = [_atividade(a) for a in db.todos(_ATIVIDADE + "ORDER BY criado_em DESC, id DESC LIMIT 5")]
    return {"usuarios": numeros, "atividadesRecentes": recentes}


@bp.get("/usuarios")
@seg.exigir_alguma("usuarios:gerenciar", "documentos:permissoes")
def usuarios():
    limite, deslocamento = paginacao()
    completo = "usuarios:gerenciar" in seg.usuario_atual()["permissoes"]
    p = {"lim": limite, "des": deslocamento}
    onde = ["TRUE"]
    if filtro("busca"):
        onde.append("(u.nome ILIKE %(busca)s OR u.email ILIKE %(busca)s)")
        p["busca"] = contem(filtro("busca"))
    if filtro("perfil"):
        onde.append("u.perfil_id = %(perfil)s")
        p["perfil"] = inteiro(filtro("perfil"), "perfil")
    if filtro("departamento"):
        onde.append("d.nome ILIKE %(depto)s")
        p["depto"] = contem(filtro("departamento"))
    if filtro("situacao") in ("ativo", "bloqueado"):
        onde.append("u.ativo" if filtro("situacao") == "ativo" else "NOT u.ativo")
    condicao = " WHERE " + " AND ".join(onde)
    total = db.um("SELECT COUNT(*)::int AS n" + _DE_USUARIO + condicao, p)["n"]
    if not completo:
        # Quem só gerencia acesso a documentos recebe o mínimo, só de usuários ativos.
        onde.append("u.ativo")
        condicao = " WHERE " + " AND ".join(onde)
        itens = db.todos("SELECT u.id, u.nome, u.email" + _DE_USUARIO + condicao +
                         " ORDER BY u.nome, u.id LIMIT %(lim)s OFFSET %(des)s", p)
        return pagina(itens, db.um("SELECT COUNT(*)::int AS n" + _DE_USUARIO + condicao, p)["n"],
                      limite, deslocamento)
    itens = db.todos(_USUARIO + _DE_USUARIO + condicao + " ORDER BY u.nome, u.id LIMIT %(lim)s OFFSET %(des)s", p)
    for item in itens:
        item["cpf"] = mascarar_cpf(item["cpf"])
    return pagina(itens, total, limite, deslocamento)


def _campos_usuario(dados, parcial):
    campos = {}
    if "nome" in dados or not parcial:
        campos["nome"] = texto(dados, "nome", 160)
    if "email" in dados or not parcial:
        campos["email"] = email(dados)
    if "cpf" in dados and not (parcial and "*" in str(dados["cpf"])):  # máscara devolvida = não mudou
        cpf = re.sub(r"[.\-\s]", "", texto(dados, "cpf", 20, obrigatorio=False))
        if cpf and not re.fullmatch(r"[0-9]{11}", cpf):
            invalido("cpf", "CPF deve ter 11 dígitos.")
        campos["cpf"] = cpf or None
    for nome, maximo in (("telefone", 30), ("cargo", 120)):
        if nome in dados:
            campos[nome] = texto(dados, nome, maximo, obrigatorio=False) or None
    if "departamento" in dados:
        depto = texto(dados, "departamento", 120, obrigatorio=False)
        campos["departamento_id"] = depto and db.um(
            "INSERT INTO departamentos (nome) VALUES (%(n)s) ON CONFLICT (nome) DO UPDATE "
            "SET nome = EXCLUDED.nome RETURNING id", {"n": depto})["id"] or None
    if "perfilId" in dados or not parcial:
        perfil = inteiro(dados.get("perfilId"), "perfilId")
        if not db.um("SELECT 1 AS ok FROM perfis_acesso WHERE id = %(id)s AND ativo", {"id": perfil}):
            invalido("perfilId", "Perfil inexistente.")
        campos["perfil_id"] = perfil
    return campos


@bp.post("/usuarios")
@seg.exigir("usuarios:gerenciar")
def criar_usuario():
    campos = {"cpf": None, "telefone": None, "cargo": None, "departamento_id": None,
              **_campos_usuario(corpo_json(), parcial=False)}
    novo = db.um(
        "INSERT INTO usuarios (nome, email, cpf, telefone, cargo, departamento_id, perfil_id) VALUES "
        "(%(nome)s, %(email)s, %(cpf)s, %(telefone)s, %(cargo)s, %(departamento_id)s, %(perfil_id)s) "
        "RETURNING id", campos)["id"]
    correio.criar_link_senha(novo, campos["email"], "convite")
    seg.auditar("usuario.cadastro", "usuario", novo, campos["nome"])
    return _usuario(novo), 201


@bp.get("/usuarios/<int:usuario_id>")
@seg.exigir("usuarios:gerenciar")
def ver_usuario(usuario_id):
    return _usuario(usuario_id)


@bp.patch("/usuarios/<int:usuario_id>")
@seg.exigir("usuarios:gerenciar")
def editar_usuario(usuario_id):
    seg.travar_gestao()
    antes = _usuario(usuario_id)
    campos = _campos_usuario(corpo_json(), parcial=True)
    if campos:
        atribuicoes = "".join(f"{c} = %({c})s, " for c in campos)  # nomes fixos de _campos_usuario
        db.executar(f"UPDATE usuarios SET {atribuicoes}atualizado_em = CURRENT_TIMESTAMP WHERE id = %(id)s",
                    {**campos, "id": usuario_id})
        if "perfil_id" in campos:
            seg.garantir_gestor()
        if campos.get("email", antes["email"]) != antes["email"]:
            # Links enviados ao e-mail antigo deixam de valer.
            db.executar("UPDATE tokens_redefinicao_senha SET usado_em = CURRENT_TIMESTAMP "
                        "WHERE usuario_id = %(id)s AND usado_em IS NULL", {"id": usuario_id})
        detalhes = {"campos": sorted(campos)}
        if "email" in campos and campos["email"] != antes["email"]:
            detalhes["emailAlterado"] = True
        seg.auditar("usuario.edicao", "usuario", usuario_id, campos.get("nome", antes["nome"]), detalhes)
    return _usuario(usuario_id)


def _mudar_situacao(usuario_id, ativo):
    seg.travar_gestao()
    u = _usuario(usuario_id)
    db.executar("UPDATE usuarios SET ativo = %(a)s, atualizado_em = CURRENT_TIMESTAMP WHERE id = %(id)s",
                {"a": ativo, "id": usuario_id})
    if not ativo:
        seg.garantir_gestor()
    seg.auditar("usuario.reativacao" if ativo else "usuario.bloqueio", "usuario", usuario_id, u["nome"])
    return _usuario(usuario_id)


@bp.post("/usuarios/<int:usuario_id>/bloquear")
@seg.exigir("usuarios:gerenciar")
def bloquear(usuario_id):
    return _mudar_situacao(usuario_id, False)


@bp.post("/usuarios/<int:usuario_id>/reativar")
@seg.exigir("usuarios:gerenciar")
def reativar(usuario_id):
    return _mudar_situacao(usuario_id, True)


@bp.get("/perfis")
@seg.exigir("usuarios:gerenciar")
def perfis():
    return db.todos(
        "SELECT p.id, p.nome, p.descricao, ARRAY(SELECT pe.codigo::text FROM perfil_permissoes pp "
        "JOIN permissoes pe ON pe.id = pp.permissao_id WHERE pp.perfil_id = p.id ORDER BY 1) AS permissoes, "
        "(SELECT COUNT(*) FROM usuarios u WHERE u.perfil_id = p.id)::int AS usuarios "
        "FROM perfis_acesso p WHERE p.ativo ORDER BY p.nome")


@bp.put("/perfis/<int:perfil_id>/permissoes")
@seg.exigir("usuarios:gerenciar")
def permissoes_do_perfil(perfil_id):
    codigos = corpo_json().get("permissoes")
    if not isinstance(codigos, list) or not all(isinstance(c, str) for c in codigos):
        invalido("permissoes", "Envie a lista de códigos.")
    codigos = sorted(set(codigos))
    seg.travar_gestao()
    perfil = db.um("SELECT nome FROM perfis_acesso WHERE id = %(id)s", {"id": perfil_id})
    if not perfil:
        raise ApiError(404, "Perfil não encontrado.")
    db.executar("DELETE FROM perfil_permissoes WHERE perfil_id = %(id)s", {"id": perfil_id})
    inseridos = db.executar(
        "INSERT INTO perfil_permissoes (perfil_id, permissao_id) SELECT %(id)s, id FROM permissoes "
        "WHERE codigo = ANY(%(c)s::text[])", {"id": perfil_id, "c": codigos}) if codigos else 0
    if inseridos != len(codigos):
        invalido("permissoes", "Há códigos de permissão desconhecidos.")
    seg.garantir_gestor()
    seg.auditar("perfil.permissoes", "perfil", perfil_id, perfil["nome"], {"permissoes": codigos})
    return {"id": perfil_id, "permissoes": codigos}


# ---------------------------------------------------------------- categorias
@bp.get("/categorias")
@seg.exigir("configuracoes:administrar")
def categorias():
    inativas = filtro("incluirInativas").lower() in ("1", "true")
    return db.todos(
        "SELECT c.id, c.nome, c.descricao, c.ativa, c.ordem, (SELECT COUNT(*) FROM documentos d "
        "WHERE d.categoria_id = c.id AND fn_usuario_pode_ver_documento(%(uid)s, d.id))::int AS total "
        "FROM categorias c" + ("" if inativas else " WHERE c.ativa") + " ORDER BY c.ordem, c.nome",
        {"uid": seg.usuario_atual()["id"]})


def _categoria(categoria_id):
    c = db.um("SELECT id, nome, descricao, ativa, ordem FROM categorias WHERE id = %(id)s", {"id": categoria_id})
    if not c:
        raise ApiError(404, "Categoria não encontrada.")
    return c


@bp.post("/categorias")
@seg.exigir("configuracoes:administrar")
def criar_categoria():
    dados = corpo_json()
    nome = texto(dados, "nome", 100)
    descricao = texto(dados, "descricao", 1000, obrigatorio=False)
    base = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")[:34] or "categoria"
    slug, n = base, 2
    while db.um("SELECT 1 AS ok FROM categorias WHERE id = %(id)s", {"id": slug}):
        slug, n = f"{base}-{n}", n + 1
    db.executar("INSERT INTO categorias (id, nome, descricao, ordem) VALUES (%(id)s, %(n)s, %(d)s, "
                "COALESCE((SELECT MAX(ordem) FROM categorias), 0) + 1)", {"id": slug, "n": nome, "d": descricao})
    seg.auditar("categoria.cadastro", "categoria", slug, nome)
    return _categoria(slug), 201


@bp.patch("/categorias/<categoria_id>")
@seg.exigir("configuracoes:administrar")
def editar_categoria(categoria_id):
    dados = corpo_json()
    c = _categoria(categoria_id)
    if "nome" in dados:
        c["nome"] = texto(dados, "nome", 100)
    if "descricao" in dados:
        c["descricao"] = texto(dados, "descricao", 1000, obrigatorio=False)
    if "ativa" in dados:
        c["ativa"] = booleano(dados, "ativa")
    db.executar("UPDATE categorias SET nome = %(nome)s, descricao = %(descricao)s, ativa = %(ativa)s, "
                "atualizado_em = CURRENT_TIMESTAMP WHERE id = %(id)s", c)
    seg.auditar("categoria.edicao", "categoria", categoria_id, c["nome"])
    return c


@bp.put("/categorias/ordem")
@seg.exigir("configuracoes:administrar")
def ordenar_categorias():
    ids = corpo_json().get("ids")
    if (not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids)
            or len(set(ids)) != len(ids)):
        invalido("ids", "Envie os ids na ordem desejada, sem repetição.")
    alterados = db.executar(
        "UPDATE categorias c SET ordem = x.pos FROM unnest(%(ids)s::text[]) WITH ORDINALITY AS x(id, pos) "
        "WHERE c.id = x.id", {"ids": ids})
    if alterados != len(ids):
        invalido("ids", "Há categorias desconhecidas.")
    seg.auditar("categoria.ordem", "categoria")
    return "", 204


# ---------------------------------------------------------------- auditoria
@bp.get("/auditoria")
@seg.exigir("auditoria:consultar")
def auditoria():
    limite, deslocamento = paginacao()
    p = {"lim": limite, "des": deslocamento}
    onde = ["TRUE"]
    if filtro("usuario"):
        onde.append("usuario_nome ILIKE %(usuario)s")
        p["usuario"] = contem(filtro("usuario"))
    if filtro("acao"):
        onde.append("acao = %(acao)s")
        p["acao"] = filtro("acao")
    if filtro("documento"):
        onde.append("entidade = 'documento' AND (entidade_id = %(doc)s OR entidade_nome ILIKE %(docnome)s)")
        p["doc"], p["docnome"] = filtro("documento"), contem(filtro("documento"))
    if filtro("de"):
        onde.append("criado_em >= %(de)s::date")
        p["de"] = data(filtro("de"), "de")
    if filtro("ate"):
        onde.append("criado_em < %(ate)s::date + 1")
        p["ate"] = data(filtro("ate"), "ate")
    condicao = " FROM auditoria WHERE " + " AND ".join(onde)
    total = db.um("SELECT COUNT(*)::int AS n" + condicao, p)["n"]
    linhas = [_atividade(a) for a in db.todos(
        "SELECT id, criado_em AS quando, usuario_nome AS usuario, acao, entidade, entidade_id, "
        "entidade_nome, detalhes" + condicao + " ORDER BY criado_em DESC, id DESC LIMIT %(lim)s OFFSET %(des)s", p)]
    return pagina(linhas, total, limite, deslocamento)


# ---------------------------------------------------------------- configurações
def _configuracoes():
    return db.um('SELECT limite_upload_mb AS "limiteUploadMb", tipos_arquivo AS "tiposArquivo" '
                 "FROM configuracoes")


@bp.get("/configuracoes")
@seg.exigir("configuracoes:administrar")
def ver_configuracoes():
    return _configuracoes()


@bp.put("/configuracoes")
@seg.exigir("configuracoes:administrar")
def salvar_configuracoes():
    dados = corpo_json()
    limite = inteiro(dados.get("limiteUploadMb"), "limiteUploadMb", 1, 25)
    tipos = dados.get("tiposArquivo")
    permitidos = {"pdf", "doc", "docx", "xls", "xlsx", "txt", "png", "jpg", "jpeg", "zip", "odt", "ods", "csv"}
    if not isinstance(tipos, list) or not tipos or not all(isinstance(t, str) and t in permitidos for t in tipos):
        invalido("tiposArquivo", "Use extensões permitidas, em minúsculas e sem ponto.")
    db.executar("UPDATE configuracoes SET limite_upload_mb = %(l)s, tipos_arquivo = %(t)s::text[], "
                "atualizado_em = CURRENT_TIMESTAMP, atualizado_por = %(u)s",
                {"l": limite, "t": sorted(set(tipos)), "u": seg.usuario_atual()["id"]})
    seg.auditar("configuracao.edicao", "configuracao", None, "Configurações gerais",
                {"limiteUploadMb": limite, "tiposArquivo": sorted(set(tipos))})
    return _configuracoes()
