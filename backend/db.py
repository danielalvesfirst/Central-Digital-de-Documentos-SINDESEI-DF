"""Acesso ao PostgreSQL: uma conexão e uma transação por requisição.

A transação é confirmada se a resposta for de sucesso e desfeita caso contrário.
Todo valor vindo do usuário entra como parâmetro (%(nome)s), nunca concatenado.
"""
import logging

import psycopg
from flask import current_app, g
from psycopg.rows import dict_row


def conexao():
    if "conn" not in g:
        g.conn = psycopg.connect(current_app.config["DATABASE_URL"], row_factory=dict_row,
                                 connect_timeout=5)
        g.conn.execute("SET search_path TO app_sindesei, public")
        g.conn.execute("SET TIME ZONE 'America/Sao_Paulo'")  # prazos viram à meia-noite de Brasília
        g.conn.commit()
    return g.conn


def transacao_propria():
    """Conexão separada, confirmada ao sair do `with` mesmo que a requisição falhe depois."""
    return psycopg.connect(current_app.config["DATABASE_URL"], connect_timeout=5)


def todos(sql, params=None):
    return conexao().execute(sql, params).fetchall()


def um(sql, params=None):
    return conexao().execute(sql, params).fetchone()


def executar(sql, params=None):
    """Executa uma escrita e devolve o número de linhas afetadas."""
    return conexao().execute(sql, params).rowcount


def depois_do_commit(funcao):
    g.setdefault("pos_commit", []).append(funcao)


def se_desfizer(funcao):
    g.setdefault("pos_rollback", []).append(funcao)


def _rodar(lista):
    for funcao in lista:
        try:
            funcao()
        except Exception:
            logging.getLogger("sindesei").exception("Falha em tarefa pós-transação")


def confirmar():
    if "conn" in g:
        g.conn.commit()
    g.pop("pos_rollback", None)
    _rodar(g.pop("pos_commit", []))


def desfazer():
    if "conn" in g:
        try:
            g.conn.rollback()
        except Exception:
            logging.getLogger("sindesei").exception("Falha no rollback")
    g.pop("pos_commit", None)
    _rodar(g.pop("pos_rollback", []))


def init_app(app):
    @app.after_request
    def finalizar(resp):
        if resp.status_code < 400:
            confirmar()
        else:
            desfazer()
        return resp

    @app.teardown_appcontext
    def fechar(_erro):
        conn = g.pop("conn", None)
        if conn is not None:
            conn.close()
