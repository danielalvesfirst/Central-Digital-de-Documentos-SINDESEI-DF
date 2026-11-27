"""Categorias, documentos, arquivos e favoritos.

Toda leitura passa por fn_usuario_pode_ver_documento.
"""
import json
import unicodedata

from flask import Blueprint, request, send_file

from .. import db
from ..services import arquivos
from ..services import seguranca as seg
from ..utils import ApiError, contem, data, filtro, inteiro, invalido, pagina, paginacao, texto

bp = Blueprint("documentos", __name__)

VISIVEL = "fn_usuario_pode_ver_documento(%(uid)s, d.id)"


@bp.get("/categorias")
@seg.exigir()
def categorias():
    u = seg.usuario_atual()
    # Inativas só aparecem para quem administra categorias (tela de Categorias do admin).
    inativas = (filtro("incluirInativas").lower() in ("1", "true")
                and "configuracoes:administrar" in u["permissoes"])
    if not inativas and "documentos:visualizar" not in u["permissoes"]:
        raise ApiError(403, "Você não tem permissão para esta ação.")
    return db.todos(
        "SELECT c.id, c.nome, c.descricao, c.ativa, c.ordem, COUNT(d.id)::int AS total FROM categorias c "
        f"LEFT JOIN documentos d ON d.categoria_id = c.id AND {VISIVEL} "
        "WHERE " + ("TRUE" if inativas else "c.ativa") + " GROUP BY c.id ORDER BY c.ordem, c.nome",
        {"uid": u["id"]})


def _consulta_base():
    return (
        "SELECT d.id, d.titulo, d.categoria_id AS categoria, d.data_documento AS data, d.assunto, "
        'd.descricao, d.classificacao, u.nome AS "criadoPor", a.extensao AS tipo, '
        'a.tamanho_bytes AS "tamanhoBytes", EXISTS (SELECT 1 FROM favoritos f WHERE f.usuario_id = %(uid)s '
        "AND f.documento_id = d.id) AS favorito, ARRAY(SELECT pk.termo::text FROM documento_palavras_chave x "
        "JOIN palavras_chave pk ON pk.id = x.palavra_chave_id WHERE x.documento_id = d.id ORDER BY 1) "
        'AS "palavrasChave"')


_TABELAS = (" FROM documentos d JOIN categorias c ON c.id = d.categoria_id "
            "LEFT JOIN usuarios u ON u.id = d.criado_por "
            "LEFT JOIN arquivos_documento a ON a.documento_id = d.id AND a.principal ")


@bp.get("/documentos")
@seg.exigir("documentos:visualizar")
def listar():
    limite, deslocamento = paginacao()
    p = {"uid": seg.usuario_atual()["id"], "lim": limite, "des": deslocamento}
    onde = [VISIVEL]
    relevancia = "0"

    for nome, sql in (("categoria", "d.categoria_id = %(categoria)s"),
                      ("classificacao", "d.classificacao = %(classificacao)s")):
        if filtro(nome):
            onde.append(sql)
            p[nome] = filtro(nome)
    if filtro("tipo"):
        onde.append("a.extensao = %(tipo)s")
        p["tipo"] = filtro("tipo").lower()
    if filtro("de"):
        onde.append("d.data_documento >= %(de)s::date")
        p["de"] = data(filtro("de"), "de")
    if filtro("ate"):
        onde.append("d.data_documento <= %(ate)s::date")
        p["ate"] = data(filtro("ate"), "ate")
    if filtro("responsavel"):
        onde.append("u.nome ILIKE %(responsavel)s")
        p["responsavel"] = contem(filtro("responsavel"))
    if filtro("favoritos").lower() in ("1", "true"):
        onde.append("EXISTS (SELECT 1 FROM favoritos f WHERE f.usuario_id = %(uid)s AND f.documento_id = d.id)")
    if filtro("busca"):
        p["busca"] = contem(filtro("busca"))
        chave = ("EXISTS (SELECT 1 FROM documento_palavras_chave x JOIN palavras_chave pk "
                 "ON pk.id = x.palavra_chave_id WHERE x.documento_id = d.id AND pk.termo ILIKE %(busca)s)")
        campos = (("d.titulo ILIKE %(busca)s", 3), ("d.assunto ILIKE %(busca)s", 2),
                  (chave, 2), ("c.nome ILIKE %(busca)s", 1))
        relevancia = " + ".join(f"(CASE WHEN {s} THEN {n} ELSE 0 END)" for s, n in campos)
        onde.append("(" + " OR ".join(s for s, _ in campos) + ")")

    ordem = {  # lista fechada: nunca usar o texto do usuário no ORDER BY
        "antigos": "d.data_documento, d.id",
        "nome_asc": "lower(d.titulo), d.id",
        "nome_desc": "lower(d.titulo) DESC, d.id",
        "relevancia": f"({relevancia}) DESC, d.data_documento DESC, d.id DESC",
    }.get(filtro("ordem"), "d.data_documento DESC, d.id DESC")

    condicao = " WHERE " + " AND ".join(onde)
    total = db.um("SELECT COUNT(*)::int AS n" + _TABELAS + condicao, p)["n"]
    itens = db.todos(_consulta_base() + _TABELAS + condicao +
                     f" ORDER BY {ordem} LIMIT %(lim)s OFFSET %(des)s", p)
    return pagina(itens, total, limite, deslocamento)


def exigir_visivel(documento_id, travar=False):
    """404 se não existe, 403 se o usuário não pode ver."""
    d = db.um(
        f"SELECT d.id, d.titulo, d.classificacao, {VISIVEL} AS pode_ver FROM documentos d "
        "WHERE d.id = %(id)s" + (" FOR UPDATE" if travar else ""),
        {"uid": seg.usuario_atual()["id"], "id": documento_id})
    if not d:
        raise ApiError(404, "Documento não encontrado.")
    if not d["pode_ver"]:
        raise ApiError(403, "Você não tem acesso a este documento.")
    return d


def _detalhe(documento_id):
    d = db.um(_consulta_base() + _TABELAS + " WHERE d.id = %(id)s",
              {"uid": seg.usuario_atual()["id"], "id": documento_id})
    d["arquivos"] = db.todos(
        'SELECT id, nome_original AS nome, extensao AS tipo, tamanho_bytes AS "tamanhoBytes", '
        'criado_em AS "criadoEm", principal FROM arquivos_documento WHERE documento_id = %(id)s '
        "ORDER BY principal DESC, id", {"id": documento_id})
    return d


@bp.get("/documentos/<int:documento_id>")
@seg.exigir("documentos:visualizar")
def detalhe(documento_id):
    exigir_visivel(documento_id)
    return _detalhe(documento_id)


# Tipos que o navegador pode exibir sem executar nada; o resto sempre baixa.
_ABRIR_NO_NAVEGADOR = {"application/pdf", "image/png", "image/jpeg", "text/plain"}


def _enviar(documento_id, arquivo_id=None):
    exigir_visivel(documento_id)
    if arquivo_id is None:
        a = db.um("SELECT id, nome_original, storage_key, mime_type FROM arquivos_documento "
                  "WHERE documento_id = %(id)s AND principal", {"id": documento_id})
    else:
        a = db.um("SELECT id, nome_original, storage_key, mime_type FROM arquivos_documento "
                  "WHERE documento_id = %(id)s AND id = %(a)s", {"id": documento_id, "a": arquivo_id})
    if not a or not arquivos.caminho(a["storage_key"]).is_file():
        raise ApiError(404, "Arquivo não disponível.")
    abrir = filtro("inline") in ("1", "true") and a["mime_type"] in _ABRIR_NO_NAVEGADOR
    seg.auditar("documento.download", "documento", documento_id, a["nome_original"], {"arquivoId": a["id"]})
    resp = send_file(arquivos.caminho(a["storage_key"]), mimetype=a["mime_type"],
                     as_attachment=not abrir, download_name=a["nome_original"])
    resp.headers["Content-Security-Policy"] = "sandbox"
    return resp


@bp.get("/documentos/<int:documento_id>/download")
@seg.exigir("documentos:visualizar")
def baixar(documento_id):
    return _enviar(documento_id)


@bp.get("/documentos/<int:documento_id>/arquivos/<int:arquivo_id>/download")
@seg.exigir("documentos:visualizar")
def baixar_anexo(documento_id, arquivo_id):
    return _enviar(documento_id, arquivo_id)


def _entrada():
    """Aceita JSON ou multipart/form-data (campo de arquivo: 'arquivo')."""
    if request.mimetype == "multipart/form-data":
        dados = request.form.to_dict()
        if "palavrasChave" in dados:
            lista = request.form.getlist("palavrasChave")
            if len(lista) == 1:
                try:
                    lido = json.loads(lista[0])
                    lista = lido if isinstance(lido, list) else lista[0].split(",")
                except ValueError:
                    lista = lista[0].split(",")
            dados["palavrasChave"] = lista
        return dados, request.files.get("arquivo")
    dados = request.get_json(silent=True)
    if not isinstance(dados, dict):
        raise ApiError(400, "Envie um objeto JSON ou um formulário válido.")
    return dados, None


def _campos(dados, parcial):
    campos = {}
    for entrada, coluna, maximo, obrigatorio in (
            ("titulo", "titulo", 240, True), ("assunto", "assunto", 300, True),
            ("descricao", "descricao", 5000, False), ("categoria", "categoria_id", 40, True)):
        if entrada in dados or (not parcial and obrigatorio):
            campos[coluna] = texto(dados, entrada, maximo, obrigatorio)
    if "data" in dados or not parcial:
        campos["data_documento"] = data(dados.get("data"), "data")
    if "categoria_id" in campos and not db.um(
            "SELECT 1 AS ok FROM categorias WHERE id = %(id)s AND ativa", {"id": campos["categoria_id"]}):
        # Na edição, manter a categoria atual (mesmo desativada) é permitido.
        if not parcial:
            invalido("categoria", "Categoria inexistente ou desativada.")
    return campos


def _classificacao(dados, atual):
    nova = dados.get("classificacao") or atual
    if nova not in ("geral", "confidencial"):
        invalido("classificacao", "Use 'geral' ou 'confidencial'.")
    if nova != atual and "documentos:permissoes" not in seg.usuario_atual()["permissoes"]:
        raise ApiError(403, "Você não pode alterar a classificação.")
    return nova


def _gravar_palavras(documento_id, palavras):
    if not isinstance(palavras, list) or len(palavras) > 20:
        invalido("palavrasChave", "Informe até 20 palavras-chave.")
    db.executar("DELETE FROM documento_palavras_chave WHERE documento_id = %(d)s", {"d": documento_id})
    for item in palavras:
        termo = texto({"p": item}, "p", 100, obrigatorio=False)
        if not termo:
            continue
        sem_acento = "".join(c for c in unicodedata.normalize("NFKD", termo.casefold())
                             if not unicodedata.combining(c))
        pid = db.um("INSERT INTO palavras_chave (termo, termo_normalizado) VALUES (%(t)s, %(n)s) "
                    "ON CONFLICT (termo_normalizado) DO UPDATE SET termo = palavras_chave.termo RETURNING id",
                    {"t": termo, "n": sem_acento[:100]})["id"]
        db.executar("INSERT INTO documento_palavras_chave (documento_id, palavra_chave_id) "
                    "VALUES (%(d)s, %(p)s) ON CONFLICT DO NOTHING", {"d": documento_id, "p": pid})


@bp.post("/documentos")
@seg.exigir("documentos:visualizar", "documentos:cadastrar")
def cadastrar():
    dados, envio = _entrada()
    campos = _campos(dados, parcial=False)
    u = seg.usuario_atual()
    novo = db.um(
        "INSERT INTO documentos (titulo, categoria_id, data_documento, assunto, descricao, classificacao, "
        "criado_por) VALUES (%(titulo)s, %(categoria_id)s, %(data_documento)s, %(assunto)s, %(descricao)s, "
        "%(classificacao)s, %(uid)s) RETURNING id",
        {"descricao": "", **campos, "classificacao": _classificacao(dados, "geral"), "uid": u["id"]})["id"]
    _gravar_palavras(novo, dados.get("palavrasChave", []))
    if envio and envio.filename:
        arquivos.salvar(novo, envio, u["id"])
    seg.auditar("documento.cadastro", "documento", novo, campos["titulo"])
    return _detalhe(novo), 201


# POST também é aceito porque alguns navegadores/servidores tratam mal multipart em PATCH.
@bp.route("/documentos/<int:documento_id>", methods=["PATCH", "POST"])
@seg.exigir("documentos:visualizar")
def editar(documento_id):
    permissoes = seg.usuario_atual()["permissoes"]
    atual = exigir_visivel(documento_id, travar=True)
    dados, envio = _entrada()
    campos = _campos(dados, parcial=True)
    nova = _classificacao(dados, atual["classificacao"])
    muda_conteudo = campos or "palavrasChave" in dados or (envio and envio.filename)
    if muda_conteudo and "documentos:editar" not in permissoes:
        raise ApiError(403, "Você não tem permissão para editar documentos.")
    if nova != atual["classificacao"]:
        campos["classificacao"] = nova
        seg.auditar("documento.classificacao", "documento", documento_id, atual["titulo"],
                    {"de": atual["classificacao"], "para": nova})
    if "categoria_id" in campos and not db.um(
            "SELECT 1 AS ok FROM categorias WHERE id = %(c)s AND (ativa OR id = "
            "(SELECT categoria_id FROM documentos WHERE id = %(d)s))",
            {"c": campos["categoria_id"], "d": documento_id}):
        invalido("categoria", "Categoria inexistente ou desativada.")
    if campos or muda_conteudo:
        # Os nomes das colunas vêm de uma lista fixa em _campos, nunca do usuário.
        atribuicoes = "".join(f"{coluna} = %({coluna})s, " for coluna in campos)
        db.executar(f"UPDATE documentos SET {atribuicoes}atualizado_em = CURRENT_TIMESTAMP WHERE id = %(id)s",
                    {**campos, "id": documento_id})
    if "palavrasChave" in dados:
        _gravar_palavras(documento_id, dados["palavrasChave"])
    if envio and envio.filename:
        arquivos.salvar(documento_id, envio, seg.usuario_atual()["id"])
    if muda_conteudo:
        seg.auditar("documento.edicao", "documento", documento_id, campos.get("titulo", atual["titulo"]))
    # Reclassificar pode tirar o acesso de quem editou; nesse caso não devolve o conteúdo.
    visivel = db.um(f"SELECT {VISIVEL} AS ok FROM documentos d WHERE d.id = %(id)s",
                    {"uid": seg.usuario_atual()["id"], "id": documento_id})["ok"]
    return _detalhe(documento_id) if visivel else ("", 204)


@bp.delete("/documentos/<int:documento_id>")
@seg.exigir("documentos:visualizar", "documentos:excluir")
def excluir(documento_id):
    d = exigir_visivel(documento_id, travar=True)
    seg.auditar("documento.exclusao", "documento", documento_id, d["titulo"])
    arquivos.remover(documento_id)
    db.executar("DELETE FROM documentos WHERE id = %(id)s", {"id": documento_id})
    return "", 204


@bp.put("/favoritos/<int:documento_id>")
@seg.exigir("documentos:visualizar")
def favoritar(documento_id):
    exigir_visivel(documento_id)
    db.executar("INSERT INTO favoritos (usuario_id, documento_id) VALUES (%(u)s, %(d)s) ON CONFLICT DO NOTHING",
                {"u": seg.usuario_atual()["id"], "d": documento_id})
    return "", 204


@bp.delete("/favoritos/<int:documento_id>")
@seg.exigir("documentos:visualizar")
def desfavoritar(documento_id):
    db.executar("DELETE FROM favoritos WHERE usuario_id = %(u)s AND documento_id = %(d)s",
                {"u": seg.usuario_atual()["id"], "d": documento_id})
    return "", 204
