"""Assistente IA: ainda não implementado.

O front trata 501 (ou o código abaixo) como "em implantação" e não simula respostas.
"""
from flask import Blueprint, jsonify

from ..services import seguranca as seg

bp = Blueprint("assistente", __name__)


@bp.route("/assistente/<path:resto>", methods=["GET", "POST"])
@seg.exigir()
def assistente(resto):
    return jsonify(codigo="ENDPOINT_NAO_IMPLEMENTADO", mensagem="Assistente IA em implantação."), 501
