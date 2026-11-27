"""Acesso a documentos confidenciais e cadastro de grupos.

O administrador vê aqui só metadados: abrir o conteúdo segue a regra comum de visibilidade.
"""
from flask import Blueprint

from .. import db
from ..services import seguranca as seg
from ..utils import (ApiError, booleano, contem, corpo_json, data, filtro, inteiro, invalido, pagina,
                     paginacao, texto)

bp = Blueprint("acesso", __name__, url_prefix="/admin")


def _documento(documento_id):
    d = db.um("SELECT id, titulo, classificacao FROM documentos WHERE id = %(id)s FOR UPDATE",
              {"id": documento_id})
    if not d:
        raise ApiError(404, "Documento não encontrado.")
    return d


@bp.get("/documentos")
@seg.exigir("documentos:permissoes")
def documentos():
    limite, deslocamento = paginacao()
    p = {"lim": limite, "des": deslocamento}
    onde = ["TRUE"]
    if filtro("busca"):  # só título: buscar em outros campos revelaria o conteúdo
        onde.append("d.titulo ILIKE %(busca)s")
        p["busca"] = contem(filtro("busca"))
    for nome, coluna in (("categoria", "d.categoria_id"), ("classificacao", "d.classificacao")):
        if filtro(nome):
            onde.append(f"{coluna} = %({nome})s")
            p[nome] = filtro(nome)
    condicao = " FROM documentos d WHERE " + " AND ".join(onde)
    total = db.um("SELECT COUNT(*)::int AS n" + condicao, p)["n"]
    vigente = ("SELECT COUNT(*) FROM documento_autorizacoes a WHERE a.documento_id = d.id "
               "AND (a.valida_ate IS NULL OR a.valida_ate >= CURRENT_DATE)")
    itens = db.todos(
        "SELECT d.id, d.titulo, d.categoria_id AS categoria, d.data_documento AS data, d.classificacao, "
        f"({vigente} AND a.usuario_id IS NOT NULL)::int AS usuarios, "
        f"({vigente} AND a.grupo_id IS NOT NULL)::int AS grupos" + condicao +
        " ORDER BY d.data_documento DESC, d.id DESC LIMIT %(lim)s OFFSET %(des)s", p)
    for item in itens:
        contagem = {"usuarios": item.pop("usuarios"), "grupos": item.pop("grupos")}
        item["autorizados"] = contagem if item["classificacao"] == "confidencial" else None
    return pagina(itens, total, limite, deslocamento)


@bp.get("/documentos/<int:documento_id>/acesso")
@seg.exigir("documentos:permissoes")
def ver_acesso(documento_id):
    d = _documento(documento_id)
    d["autorizacoes"] = db.todos(
        "SELECT a.id, CASE WHEN a.usuario_id IS NOT NULL THEN 'usuario' ELSE 'grupo' END AS tipo, "
        'COALESCE(a.usuario_id, a.grupo_id) AS "sujeitoId", COALESCE(u.nome, g.nome) AS nome, '
        'cp.nome AS "concedidoPor", a.concedido_em AS "concedidoEm", a.valida_ate AS "validaAte", '
        "COALESCE(a.valida_ate < CURRENT_DATE, FALSE) AS expirada FROM documento_autorizacoes a "
        "LEFT JOIN usuarios u ON u.id = a.usuario_id LEFT JOIN grupos g ON g.id = a.grupo_id "
        "LEFT JOIN usuarios cp ON cp.id = a.concedido_por WHERE a.documento_id = %(id)s "
        "ORDER BY a.concedido_em, a.id", {"id": documento_id})
    return d


@bp.put("/documentos/<int:documento_id>/classificacao")
@seg.exigir("documentos:permissoes")
def classificar(documento_id):
    nova = corpo_json().get("classificacao")
    if nova not in ("geral", "confidencial"):
        invalido("classificacao", "Use 'geral' ou 'confidencial'.")
    d = _documento(documento_id)
    if nova != d["classificacao"]:
        db.executar("UPDATE documentos SET classificacao = %(c)s, atualizado_em = CURRENT_TIMESTAMP "
                    "WHERE id = %(id)s", {"c": nova, "id": documento_id})
        seg.auditar("documento.classificacao", "documento", documento_id, d["titulo"],
                    {"de": d["classificacao"], "para": nova})
    return {"id": documento_id, "classificacao": nova}


def _prazo(dados):
    if not dados.get("validaAte"):
        return None
    prazo = data(dados["validaAte"], "validaAte")
    if prazo < db.um("SELECT CURRENT_DATE AS hoje")["hoje"]:  # fuso de Brasília
        invalido("validaAte", "O prazo não pode estar no passado.")
    return prazo


@bp.post("/documentos/<int:documento_id>/autorizacoes")
@seg.exigir("documentos:permissoes")
def conceder(documento_id):
    dados = corpo_json()
    tipo = dados.get("tipo")
    if tipo not in ("usuario", "grupo"):
        invalido("tipo", "Use 'usuario' ou 'grupo'.")
    sujeito = inteiro(dados.get("sujeitoId"), "sujeitoId")
    prazo = _prazo(dados)
    d = _documento(documento_id)
    tabela = "usuarios" if tipo == "usuario" else "grupos"  # valores fixos
    alvo = db.um(f"SELECT nome FROM {tabela} WHERE id = %(id)s AND ativo", {"id": sujeito})
    if not alvo:
        invalido("sujeitoId", "Destinatário inexistente ou inativo.")
    novo = db.um(
        f"INSERT INTO documento_autorizacoes (documento_id, {tipo}_id, valida_ate, concedido_por) "
        "VALUES (%(d)s, %(s)s, %(v)s, %(u)s) RETURNING id",
        {"d": documento_id, "s": sujeito, "v": prazo, "u": seg.usuario_atual()["id"]})["id"]
    seg.auditar("documento.acesso.concessao", "documento", documento_id, d["titulo"],
                {"tipo": tipo, "sujeitoId": sujeito, "nome": alvo["nome"], "validaAte": prazo})
    return {"id": novo}, 201


@bp.patch("/documentos/<int:documento_id>/autorizacoes/<int:autorizacao_id>")
@seg.exigir("documentos:permissoes")
def alterar_prazo(documento_id, autorizacao_id):
    prazo = _prazo(corpo_json())
    d = _documento(documento_id)
    if not db.executar("UPDATE documento_autorizacoes SET valida_ate = %(v)s WHERE id = %(a)s "
                       "AND documento_id = %(d)s", {"v": prazo, "a": autorizacao_id, "d": documento_id}):
        raise ApiError(404, "Autorização não encontrada.")
    seg.auditar("documento.acesso.alteracao", "documento", documento_id, d["titulo"],
                {"autorizacaoId": autorizacao_id, "validaAte": prazo})
    return "", 204


@bp.delete("/documentos/<int:documento_id>/autorizacoes/<int:autorizacao_id>")
@seg.exigir("documentos:permissoes")
def revogar(documento_id, autorizacao_id):
    d = _documento(documento_id)
    linha = db.um("DELETE FROM documento_autorizacoes WHERE id = %(a)s AND documento_id = %(d)s "
                  "RETURNING usuario_id, grupo_id", {"a": autorizacao_id, "d": documento_id})
    if not linha:
        raise ApiError(404, "Autorização não encontrada.")
    seg.auditar("documento.acesso.revogacao", "documento", documento_id, d["titulo"], linha)
    return "", 204


# ---------------------------------------------------------------- grupos
@bp.get("/grupos")
@seg.exigir()
def grupos():
    permissoes = seg.usuario_atual()["permissoes"]
    if not permissoes & {"documentos:permissoes", "usuarios:gerenciar"}:
        raise ApiError(403, "Você não tem permissão para esta ação.")
    limite, deslocamento = paginacao()
    p = {"lim": limite, "des": deslocamento}
    onde = [] if filtro("incluirInativos") in ("1", "true") else ["g.ativo"]
    if filtro("busca"):
        onde.append("g.nome ILIKE %(busca)s")
        p["busca"] = contem(filtro("busca"))
    condicao = " FROM grupos g" + (" WHERE " + " AND ".join(onde) if onde else "")
    total = db.um("SELECT COUNT(*)::int AS n" + condicao, p)["n"]
    itens = db.todos("SELECT g.id, g.nome, g.descricao, g.ativo, (SELECT COUNT(*) FROM grupo_membros m "
                     "WHERE m.grupo_id = g.id)::int AS membros" + condicao +
                     " ORDER BY g.nome LIMIT %(lim)s OFFSET %(des)s", p)
    return pagina(itens, total, limite, deslocamento)


def _grupo(grupo_id):
    g = db.um("SELECT id, nome, descricao, ativo FROM grupos WHERE id = %(id)s", {"id": grupo_id})
    if not g:
        raise ApiError(404, "Grupo não encontrado.")
    return g


@bp.post("/grupos")
@seg.exigir("usuarios:gerenciar")
def criar_grupo():
    dados = corpo_json()
    nome = texto(dados, "nome", 120)
    novo = db.um("INSERT INTO grupos (nome, descricao) VALUES (%(n)s, %(d)s) RETURNING id",
                 {"n": nome, "d": texto(dados, "descricao", 1000, obrigatorio=False)})["id"]
    seg.auditar("grupo.cadastro", "grupo", novo, nome)
    return _grupo(novo), 201


@bp.patch("/grupos/<int:grupo_id>")
@seg.exigir("usuarios:gerenciar")
def editar_grupo(grupo_id):
    """Grupos não são apagados: desativar suspende o acesso e preserva o histórico."""
    dados = corpo_json()
    g = _grupo(grupo_id)
    if "nome" in dados:
        g["nome"] = texto(dados, "nome", 120)
    if "descricao" in dados:
        g["descricao"] = texto(dados, "descricao", 1000, obrigatorio=False)
    if "ativo" in dados:
        g["ativo"] = booleano(dados, "ativo")
    db.executar("UPDATE grupos SET nome = %(nome)s, descricao = %(descricao)s, ativo = %(ativo)s "
                "WHERE id = %(id)s", g)
    seg.auditar("grupo.edicao", "grupo", grupo_id, g["nome"], {"ativo": g["ativo"]})
    return g


@bp.get("/grupos/<int:grupo_id>/membros")
@seg.exigir("usuarios:gerenciar")
def membros(grupo_id):
    _grupo(grupo_id)
    return db.todos("SELECT u.id, u.nome, u.email FROM grupo_membros m JOIN usuarios u ON u.id = m.usuario_id "
                    "WHERE m.grupo_id = %(id)s ORDER BY u.nome", {"id": grupo_id})


@bp.put("/grupos/<int:grupo_id>/membros/<int:usuario_id>")
@seg.exigir("usuarios:gerenciar")
def incluir_membro(grupo_id, usuario_id):
    g = _grupo(grupo_id)
    if db.executar("INSERT INTO grupo_membros (grupo_id, usuario_id) VALUES (%(g)s, %(u)s) "
                   "ON CONFLICT DO NOTHING", {"g": grupo_id, "u": usuario_id}):
        seg.auditar("grupo.membro.inclusao", "grupo", grupo_id, g["nome"], {"usuarioId": usuario_id})
    return "", 204


@bp.delete("/grupos/<int:grupo_id>/membros/<int:usuario_id>")
@seg.exigir("usuarios:gerenciar")
def retirar_membro(grupo_id, usuario_id):
    g = _grupo(grupo_id)
    if db.executar("DELETE FROM grupo_membros WHERE grupo_id = %(g)s AND usuario_id = %(u)s",
                   {"g": grupo_id, "u": usuario_id}):
        seg.auditar("grupo.membro.remocao", "grupo", grupo_id, g["nome"], {"usuarioId": usuario_id})
    return "", 204
