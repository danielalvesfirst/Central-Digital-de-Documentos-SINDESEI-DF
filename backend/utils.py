"""Erros da API e validação de entrada."""
import datetime as dt
import re

from flask import jsonify, request


class ApiError(Exception):
    def __init__(self, status, mensagem, campos=None):
        super().__init__(mensagem)
        self.status, self.mensagem, self.campos = status, mensagem, campos


def resposta_erro(status, mensagem, campos=None):
    corpo = {"mensagem": mensagem}
    if campos:
        corpo["campos"] = campos
    return jsonify(corpo), status


def invalido(campo, mensagem):
    raise ApiError(400, mensagem, {campo: mensagem})


def corpo_json():
    dados = request.get_json(silent=True)
    if not isinstance(dados, dict):
        raise ApiError(400, "Envie um objeto JSON válido.")
    return dados


def texto(dados, campo, maximo, obrigatorio=True):
    valor = dados.get(campo)
    if valor is None:
        valor = ""
    if not isinstance(valor, str):
        invalido(campo, "Deve ser um texto.")
    valor = valor.strip()
    if "\x00" in valor:
        invalido(campo, "Contém caracteres inválidos.")
    if obrigatorio and not valor:
        invalido(campo, "Campo obrigatório.")
    if len(valor) > maximo:
        invalido(campo, f"Máximo de {maximo} caracteres.")
    return valor


def data(valor, campo):
    try:
        return dt.date.fromisoformat(str(valor))
    except ValueError:
        invalido(campo, "Data inválida (use AAAA-MM-DD).")


def inteiro(valor, campo, minimo=1, maximo=2**62):
    if isinstance(valor, bool) or isinstance(valor, float):
        invalido(campo, "Número inválido.")
    try:
        numero = int(valor)
    except (TypeError, ValueError):
        invalido(campo, "Número inválido.")
    if not minimo <= numero <= maximo:
        invalido(campo, f"Deve estar entre {minimo} e {maximo}.")
    return numero


def booleano(dados, campo):
    if not isinstance(dados.get(campo), bool):
        invalido(campo, "Deve ser verdadeiro ou falso.")
    return dados[campo]


def email(dados, campo="email"):
    valor = texto(dados, campo, 254).lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", valor):
        invalido(campo, "E-mail inválido.")
    return valor


def contem(termo):
    """Padrão ILIKE que trata % _ e \\ como texto comum."""
    termo = termo.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{termo}%"


def filtro(nome, maximo=200):
    valor = request.args.get(nome, "").strip()[:maximo]
    return valor.replace("\x00", "")


def paginacao():
    limite = inteiro(request.args.get("limite", 20), "limite", 1, 100)
    if "pagina" in request.args:
        deslocamento = (inteiro(request.args["pagina"], "pagina", 1, 10**6) - 1) * limite
    else:
        deslocamento = inteiro(request.args.get("deslocamento", 0), "deslocamento", 0, 10**8)
    return limite, deslocamento


def pagina(itens, total, limite, deslocamento):
    """Formato de lista paginada do contrato: itens, total, pagina, limite, totalPaginas."""
    return {"itens": itens, "total": total, "pagina": deslocamento // limite + 1, "limite": limite,
            "totalPaginas": max(1, -(-total // limite))}
