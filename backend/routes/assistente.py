"""Assistente IA: resumo, sugestões de cadastro e perguntas sobre os documentos.

Sem ANTHROPIC_API_KEY responde 501 e o front mostra "em implantação".
Só vai para a IA o que o usuário pode ver; confidenciais ficam de fora, salvo IA_CONFIDENCIAIS=1.
"""
import datetime as dt
import re
from functools import wraps

from flask import Blueprint, current_app, jsonify

from .. import db
from ..services import ia
from ..services import seguranca as seg
from ..utils import ApiError, contem, corpo_json, inteiro, invalido, texto
from .documentos import VISIVEL, exigir_visivel

bp = Blueprint("assistente", __name__, url_prefix="/assistente")

# Marca, na tabela de fontes, documentos que foram enviados à IA mas não citados.
_CONTEXTO = "#contexto"
_OCULTA = "Resposta ocultada: um dos documentos usados nela não está mais disponível para você no assistente."
_IGNORAR = set("quais qual como para pelo pela sobre este esta esse essa deste desta neste nesta foram "
               "foi são está estão documento documentos recente recentes mais registrados enviados "
               "tratam resuma ano há".split())


def disponivel(funcao):
    @wraps(funcao)
    def envolvida(*args, **kwargs):
        if not seg.usuario_atual():
            raise ApiError(401, "Faça login para continuar.")
        if not ia.ativa():
            return jsonify(codigo="ENDPOINT_NAO_IMPLEMENTADO", mensagem="Assistente IA em implantação."), 501
        return seg.exigir("documentos:visualizar")(funcao)(*args, **kwargs)
    return envolvida


def _uid():
    return seg.usuario_atual()["id"]


def _limitar():
    seg.limitar(("ia", _uid()), maximo=current_app.config["IA_LIMITE"])


def _pode_enviar():
    """Condição SQL (sobre documentos d) para algo poder ir à IA."""
    extra = "" if current_app.config["IA_CONFIDENCIAIS"] else " AND d.classificacao = 'geral'"
    return VISIVEL + extra


def _ficha(d):
    return (f"id {d['id']} | título: {d['titulo']} | categoria: {d['categoria']} | data: {d['data']} | "
            f"assunto: {d['assunto']} | descrição: {(d['descricao'] or '')[:300]}")


_DOC = ("SELECT d.id, d.titulo, c.nome AS categoria, d.data_documento AS data, d.assunto, d.descricao, "
        "d.classificacao FROM documentos d JOIN categorias c ON c.id = d.categoria_id ")


def _arquivo(documento_id):
    return db.um("SELECT extensao, tamanho_bytes, storage_key FROM arquivos_documento "
                 "WHERE documento_id = %(d)s AND principal", {"d": documento_id})


def _documento_do_pedido():
    ident = inteiro(corpo_json().get("documentoId"), "documentoId")
    exigir_visivel(ident)
    d = db.um(_DOC + "WHERE d.id = %(id)s", {"id": ident})
    if d["classificacao"] != "geral" and not current_app.config["IA_CONFIDENCIAIS"]:
        raise ApiError(403, "Documentos confidenciais não são enviados ao assistente.")
    bloco = ia.conteudo_do_arquivo(_arquivo(ident))
    if not bloco:
        raise ApiError(400, "O assistente só lê arquivos PDF, DOCX ou TXT de até "
                            f"{current_app.config['IA_MAX_MB']} MB.")
    return d, bloco


def _pedir(sistema, instrucao, bloco, esquema):
    mensagens = [{"role": "user", "content": [bloco, {"type": "text", "text": instrucao}]}]
    db.confirmar()  # não segura transação aberta enquanto a IA responde
    if not ia.cabe(sistema, mensagens):
        raise ApiError(413, "O documento é grande demais para o assistente.")
    return ia.perguntar(sistema, mensagens, esquema)


@bp.post("/resumo")
@disponivel
def resumo():
    d, bloco = _documento_do_pedido()
    _limitar()
    r = _pedir(ia.PROMPT_RESUMO, "Ficha do cadastro: " + _ficha(d), bloco, ia.ESQUEMA_RESUMO)
    seg.auditar("assistente.resumo", "documento", d["id"], d["titulo"])
    return {"resumo": str(r["resumo"]), "fontes": [{"documentoId": d["id"], "titulo": d["titulo"]}]}


@bp.post("/sugestoes")
@disponivel
def sugestoes():
    """Só sugere: quem grava é a pessoa, no formulário do documento."""
    d, bloco = _documento_do_pedido()
    _limitar()
    cats = db.todos("SELECT id, nome FROM categorias WHERE ativa ORDER BY ordem")
    lista = "; ".join(f"{c['id']} = {c['nome']}" for c in cats)
    r = _pedir(ia.PROMPT_SUGESTOES, f"Categorias disponíveis: {lista}\nTítulo: {d['titulo']}", bloco,
               ia.ESQUEMA_SUGESTOES)
    seg.auditar("assistente.sugestao", "documento", d["id"], d["titulo"])
    return {"categoria": r["categoria"] if r["categoria"] in {c["id"] for c in cats} else "",
            "palavrasChave": [str(p)[:100] for p in r["palavrasChave"]][:6],
            "assunto": str(r["assunto"])[:300], "descricao": str(r["descricao"])[:5000]}


def _conversa(conversa_id):
    c = db.um("SELECT id, titulo FROM assistente_conversas WHERE id = %(id)s AND usuario_id = %(u)s",
              {"id": conversa_id, "u": _uid()})
    if not c:
        raise ApiError(404, "Conversa não encontrada.")
    return c


def _mensagens(conversa_id):
    """Histórico, ocultando respostas baseadas em documento que a pessoa não pode mais usar."""
    p = {"c": conversa_id, "uid": _uid()}
    linhas = db.todos('SELECT id, papel, texto, criada_em AS "criadaEm" FROM assistente_mensagens '
                      "WHERE conversa_id = %(c)s ORDER BY criada_em, id", p)
    fontes = db.todos(
        f"SELECT f.mensagem_id, d.id, d.titulo, f.trecho, ({_pode_enviar()}) AS ok "
        "FROM assistente_mensagem_fontes f JOIN documentos d ON d.id = f.documento_id "
        "JOIN assistente_mensagens m ON m.id = f.mensagem_id WHERE m.conversa_id = %(c)s ORDER BY d.id", p)
    for m in linhas:
        suas = [f for f in fontes if f["mensagem_id"] == m["id"]]
        oculta = not all(f["ok"] for f in suas)
        if oculta:
            m["texto"] = _OCULTA
        m["fontes"] = [] if oculta else [{"documentoId": f["id"], "titulo": f["titulo"]}
                                         for f in suas if f["trecho"] != _CONTEXTO]
    return linhas


@bp.get("/conversas")
@disponivel
def conversas():
    return db.todos('SELECT id, titulo, atualizada_em AS "atualizadaEm" FROM assistente_conversas '
                    "WHERE usuario_id = %(u)s ORDER BY atualizada_em DESC, id DESC LIMIT 50", {"u": _uid()})


@bp.get("/conversas/<int:conversa_id>")
@disponivel
def conversa(conversa_id):
    c = _conversa(conversa_id)
    return {**c, "mensagens": _mensagens(conversa_id)}


def _buscar(pergunta):
    """Documentos mais ligados à pergunta (pelo cadastro) e, depois, os mais recentes."""
    palavras = [w for w in re.findall(r"\w{3,}", pergunta.lower()) if w not in _IGNORAR][:8]
    p = {"uid": _uid()}
    pontos = ["0"]
    for i, palavra in enumerate(palavras):
        p[f"p{i}"] = contem(palavra)
        pontos.append(
            f"(CASE WHEN d.titulo ILIKE %(p{i})s THEN 3 ELSE 0 END) + "
            f"(CASE WHEN d.assunto ILIKE %(p{i})s OR d.descricao ILIKE %(p{i})s OR c.nome ILIKE %(p{i})s "
            "OR EXISTS (SELECT 1 FROM documento_palavras_chave x JOIN palavras_chave k "
            f"ON k.id = x.palavra_chave_id WHERE x.documento_id = d.id AND k.termo ILIKE %(p{i})s) "
            "THEN 1 ELSE 0 END)")
    return db.todos(
        "SELECT d.id, d.titulo, c.nome AS categoria, d.data_documento AS data, d.assunto, d.descricao, "
        f"({' + '.join(pontos)}) AS pontos FROM documentos d JOIN categorias c ON c.id = d.categoria_id "
        f"WHERE {_pode_enviar()} ORDER BY pontos DESC, d.data_documento DESC, d.id DESC LIMIT 30", p)


@bp.post("/mensagens")
@disponivel
def mensagem():
    dados = corpo_json()
    pergunta = texto(dados, "texto", 2000)
    conversa_id = dados.get("conversaId")
    if conversa_id is not None:
        conversa_id = _conversa(inteiro(conversa_id, "conversaId"))["id"]
    _limitar()

    docs = _buscar(pergunta)
    anteriores = [{"role": "user" if m["papel"] == "usuario" else "assistant", "content": m["texto"]}
                  for m in (_mensagens(conversa_id)[-6:] if conversa_id else [])]
    acervo = (f"Data de hoje: {dt.date.today().isoformat()}.\nDocumentos que posso consultar:\n"
              + ("\n".join(_ficha(d) for d in docs) or "(nenhum)"))
    conteudos = []
    # Envia o texto completo de até 2 documentos que combinam com a pergunta.
    for d in [d for d in docs if d["pontos"] > 0][:2]:
        bloco = ia.conteudo_do_arquivo(_arquivo(d["id"]))
        if bloco:
            conteudos += [{"type": "text", "text": f"A seguir, o arquivo do documento id {d['id']}."}, bloco]

    def montar(extras):
        return anteriores + [{"role": "user", "content": [
            {"type": "text", "text": acervo}, *extras, {"type": "text", "text": "Pergunta: " + pergunta}]}]

    db.confirmar()
    mensagens = montar(conteudos)
    if not ia.cabe(ia.PROMPT_CONVERSA, mensagens):
        mensagens = montar([])  # arquivos grandes demais: responde só com os dados de cadastro
        if not ia.cabe(ia.PROMPT_CONVERSA, mensagens):
            raise ApiError(413, "Conversa longa demais. Comece uma nova conversa.")
    r = ia.perguntar(ia.PROMPT_CONVERSA, mensagens, ia.ESQUEMA_CONVERSA)
    resposta = str(r["resposta"]).strip()
    if not resposta:
        invalido("texto", "O assistente não conseguiu responder. Reformule a pergunta.")

    if conversa_id is None:
        conversa_id = db.um("INSERT INTO assistente_conversas (usuario_id, titulo) VALUES (%(u)s, %(t)s) "
                            "RETURNING id", {"u": _uid(), "t": pergunta[:200]})["id"]
    else:
        db.executar("UPDATE assistente_conversas SET atualizada_em = CURRENT_TIMESTAMP WHERE id = %(id)s",
                    {"id": conversa_id})
    inserir = ("INSERT INTO assistente_mensagens (conversa_id, papel, texto, criada_em) VALUES "
               "(%(c)s, %(p)s, %(t)s, clock_timestamp()) RETURNING id, criada_em")
    db.um(inserir, {"c": conversa_id, "p": "usuario", "t": pergunta})
    nova = db.um(inserir, {"c": conversa_id, "p": "assistente", "t": resposta})

    citados = {i for i in r["fontes"] if isinstance(i, int)}
    fontes = []
    for d in docs:
        citado = d["id"] in citados
        db.executar("INSERT INTO assistente_mensagem_fontes (mensagem_id, documento_id, trecho) "
                    "SELECT %(m)s, id, %(t)s FROM documentos WHERE id = %(d)s",
                    {"m": nova["id"], "d": d["id"], "t": None if citado else _CONTEXTO})
        if citado:
            fontes.append({"documentoId": d["id"], "titulo": d["titulo"]})
    seg.auditar("assistente.pergunta", "assistente", conversa_id, None, {"documentos": [d["id"] for d in docs]})
    return {"conversaId": conversa_id,
            "mensagem": {"id": nova["id"], "papel": "assistente", "texto": resposta,
                         "criadaEm": nova["criada_em"], "fontes": fontes}}
