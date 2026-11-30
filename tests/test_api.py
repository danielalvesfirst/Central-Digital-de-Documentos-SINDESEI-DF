"""Testes da API contra um PostgreSQL real.

Use um banco DESCARTÁVEL (o schema app_sindesei é apagado e recriado):
    TEST_DATABASE_URL=postgresql://postgres@localhost/sindesei_teste pytest
"""
import io
import json
import os
import socketserver
import struct
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psycopg
import pytest

from backend.app import create_app
from backend.services import seguranca

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="defina TEST_DATABASE_URL (banco descartável)")
RAIZ = Path(__file__).resolve().parent.parent
SENHA = "senha-de-teste-123"
PDF = b"%PDF-1.4 conteudo de teste"


@pytest.fixture()
def app(tmp_path):
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS app_sindesei CASCADE")
        for nome in ("schema.sql", "seed.sql"):
            c.execute((RAIZ / "database" / nome).read_text(encoding="utf-8"))
        c.execute("SET search_path TO app_sindesei")
        for nome, email, perfil in (("Admin", "admin@t.invalid", "administrador"),
                                    ("Editora", "editora@t.invalid", "editor"),
                                    ("Comum", "comum@t.invalid", "usuario_comum")):
            c.execute("INSERT INTO usuarios (nome, email, senha_hash, perfil_id) SELECT %(n)s, %(e)s, %(s)s, id "
                      "FROM perfis_acesso WHERE codigo = %(p)s",
                      {"n": nome, "e": email, "s": seguranca.gerar_hash(SENHA), "p": perfil})
    return create_app({"TESTING": True, "SECRET_KEY": "x" * 40, "DATABASE_URL": URL,
                       "STORAGE_DIR": str(tmp_path), "SESSION_COOKIE_SECURE": False, "API_PREFIX": "/api",
                       "CLAMAV_HOST": "", "SMTP_HOST": "",
                       "ANTHROPIC_API_KEY": "", "IA_CONFIDENCIAIS": False, "IA_LIMITE": 10, "IA_MAX_TOKENS": 50000,
                       "IA_MAX_MB": 10, "IA_URL": "http://127.0.0.1:1"})


def entrar(app, quem):
    cliente = app.test_client()
    r = cliente.post("/api/auth/login", json={"email": f"{quem}@t.invalid", "senha": SENHA})
    assert r.status_code == 200, r.json
    return cliente


def novo_documento(cliente, titulo="Ata de teste", **extra):
    return cliente.post("/api/documentos", json={
        "titulo": titulo, "categoria": "atas", "data": "2026-11-01", "assunto": "Reunião", **extra})


def id_de(admin, email):
    return admin.get(f"/api/admin/usuarios?busca={email}").json["itens"][0]["id"]


def test_exige_login_e_nao_revela_credenciais(app):
    c = app.test_client()
    assert c.get("/api/documentos").status_code == 401
    a = c.post("/api/auth/login", json={"email": "admin@t.invalid", "senha": "errada"})
    b = c.post("/api/auth/login", json={"email": "ninguem@t.invalid", "senha": "errada"})
    assert (a.status_code, a.json) == (b.status_code, b.json) and a.status_code == 401


def test_limite_de_tentativas(app):
    c = app.test_client()
    dados = {"email": "admin@t.invalid", "senha": "errada"}
    codigos = [c.post("/api/auth/login", json=dados).status_code for _ in range(6)]
    assert codigos == [401] * 5 + [429]
    # Outro processo (outra instância da aplicação) enxerga o mesmo bloqueio.
    outra = create_app(dict(app.config))
    assert outra.test_client().post("/api/auth/login", json=dados).status_code == 429
    with psycopg.connect(URL, autocommit=True) as banco:  # passada a janela, libera
        banco.execute("UPDATE app_sindesei.tentativas SET criada_em = criada_em - interval '16 minutes'")
    assert c.post("/api/auth/login", json=dados).status_code == 401


def test_login_certo_zera_a_contagem(app):
    c = app.test_client()
    errada = {"email": "admin@t.invalid", "senha": "errada"}
    for _ in range(4):
        assert c.post("/api/auth/login", json=errada).status_code == 401
    entrar(app, "admin")
    assert [c.post("/api/auth/login", json=errada).status_code for _ in range(6)] == [401] * 5 + [429]


def test_migracao_do_limite_pode_repetir(app):
    with psycopg.connect(URL, autocommit=True) as banco:
        banco.execute("DROP TABLE app_sindesei.tentativas")
    for _ in range(2):
        r = app.test_cli_runner().invoke(args=["atualizar-banco"])
        assert r.exit_code == 0, r.output
    entrar(app, "admin")


class _ClamdFalso(socketserver.BaseRequestHandler):
    """Imita o comando INSTREAM: acusa vírus quando o conteúdo traz a palavra INFECTADO."""
    def handle(self):
        f = self.request.makefile("rb")
        assert f.read(10) == b"zINSTREAM\0"
        conteudo = b""
        while tamanho := struct.unpack(">I", f.read(4))[0]:
            conteudo += f.read(tamanho)
        achou = b"INFECTADO" in conteudo or b"EICAR" in conteudo
        self.request.sendall((b"stream: Teste FOUND" if achou else b"stream: OK") + b"\0")


def test_antivirus_nos_uploads(app, tmp_path):
    editora = entrar(app, "editora")

    def enviar(conteudo):
        return editora.post("/api/documentos", content_type="multipart/form-data", data={
            "titulo": "Verificado", "categoria": "atas", "data": "2026-11-01", "assunto": "x",
            "arquivo": (io.BytesIO(conteudo), "a.pdf")})

    def foto(conteudo):
        return editora.post("/api/me/foto", content_type="multipart/form-data",
                            data={"foto": (io.BytesIO(conteudo), "eu.png")})

    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), _ClamdFalso) as servidor:
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        app.config.update(CLAMAV_HOST="127.0.0.1", CLAMAV_PORT=servidor.server_address[1])
        antes = editora.get("/api/documentos").json["total"]
        ruim = enviar(PDF + b" INFECTADO")
        assert ruim.status_code == 400 and "arquivo" in ruim.json["campos"]
        assert foto(b"\x89PNG\r\n\x1a\nINFECTADO").status_code == 400
        assert editora.get("/api/documentos").json["total"] == antes and list(tmp_path.iterdir()) == []
        assert enviar(PDF + b"0" * 200_000).status_code == 201
        comando = app.test_cli_runner().invoke(args=["testar-antivirus"])
        assert comando.exit_code == 0, comando.output
        servidor.shutdown()
    # Antivírus ligado mas fora do ar: recusa em vez de aceitar sem verificar.
    assert enviar(PDF).status_code == 503
    assert editora.get("/api/documentos").json["total"] == antes + 1


def test_comando_de_teste_de_email(app, monkeypatch):
    enviados = []
    monkeypatch.setattr("backend.services.email.enviar_mensagem", lambda cfg, para, *_: enviados.append(para))
    rodar = lambda: app.test_cli_runner().invoke(args=["testar-email", "a@t.invalid"])
    app.config["SMTP_HOST"] = ""
    assert rodar().exit_code != 0 and not enviados
    app.config["SMTP_HOST"] = "smtp.t.invalid"
    assert rodar().exit_code == 0 and enviados == ["a@t.invalid"]


def test_outra_origem_e_barrada(app):
    c = entrar(app, "editora")
    r = c.post("/api/auth/logout", headers={"Origin": "https://exemplo.invalid"})
    assert r.status_code == 403


def test_permissoes_por_perfil(app):
    comum, editora = entrar(app, "comum"), entrar(app, "editora")
    assert novo_documento(comum).status_code == 403
    d = novo_documento(editora)
    assert d.status_code == 201, d.json
    assert editora.delete(f"/api/documentos/{d.json['id']}").status_code == 403
    assert editora.get("/api/admin/usuarios").status_code == 403
    assert novo_documento(editora, classificacao="confidencial").status_code == 403


def test_validacao(app):
    editora = entrar(app, "editora")
    assert novo_documento(editora, titulo="  ").status_code == 400
    r = editora.post("/api/documentos", json={"titulo": "x", "categoria": "nao", "data": "2026-01-01",
                                              "assunto": "x"})
    assert r.status_code == 400 and "categoria" in r.json["campos"]
    assert editora.get("/api/documentos?de=ontem").status_code == 400


def test_busca_filtros_e_favoritos(app):
    editora = entrar(app, "editora")
    d = novo_documento(editora, palavrasChave=["Orçamento"]).json
    for consulta in ("busca=or%C3%A7amento", "busca=ata", "categoria=atas&de=2026-01-01&ate=2026-12-31",
                     "ordem=relevancia&busca=teste", "ordem=nome_asc", "responsavel=Editora"):
        ids = [i["id"] for i in editora.get(f"/api/documentos?{consulta}").json["itens"]]
        assert d["id"] in ids, consulta
    assert editora.get("/api/documentos?busca=%25%25%25").json["total"] == 0
    assert editora.put(f"/api/favoritos/{d['id']}").status_code == 204
    assert editora.get("/api/documentos?favoritos=1").json["total"] == 1
    assert editora.delete(f"/api/favoritos/{d['id']}").status_code == 204
    assert editora.get("/api/documentos?favoritos=1").json["total"] == 0


def test_confidencial(app):
    admin, editora, comum = (entrar(app, q) for q in ("admin", "editora", "comum"))
    ident = novo_documento(editora, titulo="Sigiloso").json["id"]
    assert admin.put(f"/api/admin/documentos/{ident}/classificacao",
                     json={"classificacao": "confidencial"}).status_code == 200
    # Quem criou continua vendo; o administrador só gerencia.
    assert editora.get(f"/api/documentos/{ident}").status_code == 200
    assert admin.get(f"/api/documentos/{ident}").status_code == 403
    assert admin.delete(f"/api/documentos/{ident}").status_code == 403
    assert comum.get(f"/api/documentos/{ident}").status_code == 403
    assert comum.put(f"/api/favoritos/{ident}").status_code == 403
    assert comum.get("/api/documentos?busca=Sigiloso").json["total"] == 0
    item = admin.get("/api/admin/documentos?busca=Sigiloso").json["itens"][0]
    assert "assunto" not in item and item["autorizados"] == {"usuarios": 0, "grupos": 0}

    grupo = admin.post("/api/admin/grupos", json={"nome": "Diretoria"}).json["id"]
    uid = id_de(admin, "comum@t.invalid")
    assert admin.put(f"/api/admin/grupos/{grupo}/membros/{uid}").status_code == 204
    base = f"/api/admin/documentos/{ident}/autorizacoes"
    assert admin.post(base, json={"tipo": "grupo", "sujeitoId": grupo,
                                  "validaAte": "2020-01-01"}).status_code == 400
    aut = admin.post(base, json={"tipo": "grupo", "sujeitoId": grupo})
    assert aut.status_code == 201, aut.json
    assert admin.post(base, json={"tipo": "grupo", "sujeitoId": grupo}).status_code == 409
    assert comum.get(f"/api/documentos/{ident}").status_code == 200
    admin.patch(f"/api/admin/grupos/{grupo}", json={"ativo": False})
    assert comum.get(f"/api/documentos/{ident}").status_code == 403
    admin.patch(f"/api/admin/grupos/{grupo}", json={"ativo": True})
    assert len(admin.get(f"/api/admin/documentos/{ident}/acesso").json["autorizacoes"]) == 1
    assert admin.delete(f"{base}/{aut.json['id']}").status_code == 204
    assert comum.get(f"/api/documentos/{ident}").status_code == 403


def test_arquivo(app, tmp_path):
    editora, admin = entrar(app, "editora"), entrar(app, "admin")

    def enviar(nome, conteudo, url="/api/documentos", cliente=editora):
        return cliente.post(url, content_type="multipart/form-data", data={
            "titulo": "Com arquivo", "categoria": "atas", "data": "2026-11-01", "assunto": "x",
            "palavrasChave": "a,b", "arquivo": (io.BytesIO(conteudo), nome)})

    antes = editora.get("/api/documentos").json["total"]  # o seed traz documentos fictícios
    assert enviar("virus.exe", b"MZ").status_code == 400
    assert enviar("falso.pdf", b"nao sou pdf").status_code == 400
    assert enviar("grande.pdf", b"%PDF-" + b"0" * (25 * 1024 * 1024)).status_code == 413
    assert editora.get("/api/documentos").json["total"] == antes  # nada ficou pela metade
    r = enviar("../../ata.pdf", PDF)
    assert r.status_code == 201, r.json
    assert r.json["arquivos"][0]["nome"] == "ata.pdf" and r.json["palavrasChave"] == ["a", "b"]
    ident = r.json["id"]
    baixado = editora.get(f"/api/documentos/{ident}/download")
    assert baixado.data == PDF and "attachment" in baixado.headers["Content-Disposition"]
    baixado.close()
    aberto = editora.get(f"/api/documentos/{ident}/download?inline=1")
    assert aberto.data == PDF and "inline" in aberto.headers["Content-Disposition"]
    aberto.close()
    anexo = editora.get(f"/api/documentos/{ident}/arquivos/{r.json['arquivos'][0]['id']}/download")
    assert anexo.status_code == 200 and anexo.data == PDF
    anexo.close()
    assert editora.get(f"/api/documentos/{ident}/arquivos/999999/download").status_code == 404
    assert enviar("nova.pdf", PDF + b"2", url=f"/api/documentos/{ident}").status_code == 200
    assert len(list(tmp_path.iterdir())) == 1  # o arquivo anterior foi removido
    assert admin.delete(f"/api/documentos/{ident}").status_code == 204
    assert list(tmp_path.iterdir()) == []
    historico = admin.get(f"/api/admin/auditoria?documento={ident}").json["itens"]
    assert historico[0]["acao"] == "documento.exclusao"
    assert historico[0]["recurso"]["nome"] == "Com arquivo"


def test_usuarios_convite_bloqueio_e_ultimo_admin(app, monkeypatch):
    admin, comum = entrar(app, "admin"), entrar(app, "comum")
    links = []
    monkeypatch.setattr("backend.services.email._enviar", lambda cfg, para, tipo, link: links.append(link))
    monkeypatch.setattr("threading.Thread.start", lambda self: self.run())
    perfil = next(p for p in admin.get("/api/admin/perfis").json if p["nome"] == "Usuário comum")
    novo = admin.post("/api/admin/usuarios", json={
        "nome": "Nova", "email": "nova@t.invalid", "cpf": "123.456.789-01", "departamento": "Jurídico",
        "perfilId": perfil["id"]})
    assert novo.status_code == 201, novo.json
    assert novo.json["cpf"] == "***.456.***-**" and novo.json["convitePendente"]
    assert admin.post("/api/admin/usuarios", json={
        "nome": "Dup", "email": "NOVA@t.invalid", "perfilId": perfil["id"]}).status_code == 409
    token = links[0].split("token=")[1]
    c = app.test_client()
    corpo = {"token": token, "senha": SENHA}
    assert c.post("/api/auth/redefinir", json=corpo).status_code == 204
    assert c.post("/api/auth/redefinir", json=corpo).status_code == 400  # uso único
    entrar(app, "nova")

    uid = id_de(admin, "comum@t.invalid")
    assert admin.post(f"/api/admin/usuarios/{uid}/bloquear").status_code == 200
    assert comum.get("/api/me").status_code == 401  # sessão aberta cai na hora

    eu = admin.get("/api/me").json["id"]
    assert admin.post(f"/api/admin/usuarios/{eu}/bloquear").status_code == 409
    assert admin.patch(f"/api/admin/usuarios/{eu}", json={"perfilId": perfil["id"]}).status_code == 409
    meu_perfil = next(p for p in admin.get("/api/admin/perfis").json if p["nome"] == "Administrador")
    assert admin.put(f"/api/admin/perfis/{meu_perfil['id']}/permissoes",
                     json={"permissoes": []}).status_code == 409
    assert admin.get("/api/admin/resumo").status_code == 200


def test_troca_de_senha_derruba_outras_sessoes(app):
    a, b = entrar(app, "comum"), entrar(app, "comum")
    r = a.post("/api/me/senha", json={"senhaAtual": SENHA, "novaSenha": "outra-senha-456"})
    assert r.status_code == 204
    assert a.get("/api/me").status_code == 200
    assert b.get("/api/me").status_code == 401
    assert a.patch("/api/me", json={"telefone": "61 0000-0000"}).status_code == 200
    assert a.post("/api/auth/recuperar", json={"email": "x@t.invalid"}).status_code == 204


def test_categorias_e_configuracoes(app):
    admin, editora = entrar(app, "admin"), entrar(app, "editora")
    c = admin.post("/api/admin/categorias", json={"nome": "Notas Técnicas"})
    assert c.status_code == 201 and c.json["id"] == "notas-tecnicas"
    ids = [x["id"] for x in admin.get("/api/admin/categorias?incluirInativas=1").json]
    assert admin.put("/api/admin/categorias/ordem", json={"ids": ids[::-1]}).status_code == 204
    assert editora.get("/api/categorias").json[0]["id"] == ids[-1]
    assert admin.patch("/api/admin/categorias/notas-tecnicas", json={"ativa": False}).status_code == 200
    assert "notas-tecnicas" not in [x["id"] for x in editora.get("/api/categorias").json]
    assert admin.put("/api/admin/configuracoes",
                     json={"limiteUploadMb": 26, "tiposArquivo": ["pdf"]}).status_code == 400
    r = admin.put("/api/admin/configuracoes", json={"limiteUploadMb": 25, "tiposArquivo": ["pdf"]})
    assert r.status_code == 200 and r.json == {"limiteUploadMb": 25, "tiposArquivo": ["pdf"]}
    assert editora.get("/api/admin/configuracoes").status_code == 403


# ----------------------------------------------------------------- contrato com o front (API.md)
def test_formato_de_erro_e_paginacao(app):
    c = app.test_client()
    r = c.get("/api/documentos")
    assert r.status_code == 401 and r.json["mensagem"]
    editora = entrar(app, "editora")
    r = editora.post("/api/documentos", json={"titulo": "", "categoria": "atas", "data": "2026-01-01", "assunto": "x"})
    assert r.status_code == 400 and r.json["mensagem"] and "titulo" in r.json["campos"]
    lista = editora.get("/api/documentos?limite=1").json
    assert set(lista) == {"itens", "total", "pagina", "limite", "totalPaginas"}
    assert lista["limite"] == 1 and lista["pagina"] == 1 and lista["totalPaginas"] == max(1, lista["total"])
    assert editora.get("/api/documentos?limite=1&pagina=2").json["pagina"] == 2
    admin = entrar(app, "admin")
    for rota in ("usuarios", "auditoria", "grupos", "documentos"):
        assert "totalPaginas" in admin.get(f"/api/admin/{rota}").json, rota


def test_assistente_responde_501_e_nao_simula(app):
    assert app.test_client().get("/api/assistente/conversas").status_code == 401
    admin = entrar(app, "admin")
    for metodo, rota in (("get", "/api/assistente/conversas"), ("post", "/api/assistente/mensagens"),
                         ("post", "/api/assistente/resumo")):
        r = getattr(admin, metodo)(rota)
        assert r.status_code == 501 and r.json["codigo"] == "ENDPOINT_NAO_IMPLEMENTADO"


def test_categorias_inativas_so_para_quem_administra(app):
    admin, editora = entrar(app, "admin"), entrar(app, "editora")
    admin.patch("/api/admin/categorias/eventos", json={"ativa": False})
    ids = lambda c, q="": [x["id"] for x in c.get("/api/categorias" + q).json]
    assert "eventos" not in ids(editora, "?incluirInativas=1")
    assert "eventos" not in ids(admin)
    todas = admin.get("/api/categorias?incluirInativas=1").json
    assert next(x for x in todas if x["id"] == "eventos")["ativa"] is False
    assert all({"id", "nome", "descricao", "total"} <= set(x) for x in todas)


def test_resumo_e_atividade_no_formato_do_contrato(app):
    admin = entrar(app, "admin")
    r = admin.get("/api/admin/resumo").json
    assert set(r["usuarios"]) == {"total", "ativos", "bloqueados"}
    a = r["atividadesRecentes"][0]
    assert set(a["recurso"]) == {"tipo", "id", "nome"} and a["acao"] and a["quando"] and a["usuario"]


def test_busca_minima_de_usuarios_para_quem_gerencia_acesso(app):
    admin, editora = entrar(app, "admin"), entrar(app, "editora")
    assert editora.get("/api/admin/usuarios?limite=8").status_code == 403
    perfil = next(p for p in admin.get("/api/admin/perfis").json if p["nome"] == "Editor")
    assert admin.put(f"/api/admin/perfis/{perfil['id']}/permissoes", json={
        "permissoes": perfil["permissoes"] + ["documentos:permissoes"]}).status_code == 200
    itens = editora.get("/api/admin/usuarios?situacao=ativo&limite=8").json["itens"]
    assert itens and all(set(i) == {"id", "nome", "email"} for i in itens)
    assert editora.get("/api/admin/grupos").status_code == 200
    assert editora.post("/api/admin/usuarios", json={}).status_code == 403


def test_foto_de_perfil(app, tmp_path):
    c = entrar(app, "comum")
    assert c.get("/api/me").json["fotoUrl"] is None
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 50

    def enviar(conteudo, nome="eu.png"):
        return c.post("/api/me/foto", content_type="multipart/form-data",
                      data={"foto": (io.BytesIO(conteudo), nome)})
    assert enviar(b"GIF89a...").status_code == 400
    assert enviar(b"%PDF-1.4 x", "eu.png").status_code == 400
    r = enviar(png)
    assert r.status_code == 200 and r.json["fotoUrl"].startswith("/api/me/foto")
    assert c.get("/api/me").json["fotoUrl"] == r.json["fotoUrl"]
    foto = c.get("/api/me/foto")
    assert foto.status_code == 200 and foto.data == png and foto.mimetype == "image/png"
    foto.close()
    enviar(png + b"1")
    assert len(list(tmp_path.iterdir())) == 1  # a foto anterior foi removida
    assert app.test_client().get("/api/me/foto").status_code == 401


def test_regra_de_senha_do_front(app):
    c = entrar(app, "comum")
    for ruim in ("curta1!", "semnumero!!", "semespecial123"):
        r = c.post("/api/me/senha", json={"senhaAtual": SENHA, "novaSenha": ruim})
        assert r.status_code == 400, ruim
    assert c.post("/api/me/senha", json={"senhaAtual": SENHA, "novaSenha": "abcdef1!"}).status_code == 204


def test_link_de_senha_aponta_para_a_tela_do_front(app, monkeypatch):
    admin = entrar(app, "admin")
    links = []
    monkeypatch.setattr("backend.services.email._enviar", lambda cfg, para, tipo, link: links.append(link))
    monkeypatch.setattr("threading.Thread.start", lambda self: self.run())
    assert app.test_client().post("/api/auth/recuperar", json={"email": "admin@t.invalid"}).status_code == 204
    assert "/senhanova.html?token=" in links[0]


# ----------------------------------------------------------------- assistente IA (API simulada)
@pytest.fixture()
def api_ia(app):
    """Servidor local no lugar da API: guarda o que recebeu e devolve o que o teste mandar."""
    estado = {"pedidos": [], "resposta": {}, "status": 200, "tokens": 100, "stop": "end_turn", "chave": None}

    class Falsa(BaseHTTPRequestHandler):
        def do_POST(self):
            corpo = json.loads(self.rfile.read(int(self.headers["content-length"])))
            estado["chave"] = self.headers["x-api-key"]
            if self.path.endswith("count_tokens"):
                saida = {"input_tokens": estado["tokens"]}
            else:
                estado["pedidos"].append(corpo)
                saida = {"stop_reason": estado["stop"], "content": [
                    {"type": "thinking", "thinking": ""}, {"type": "text", "text": json.dumps(estado["resposta"])}]}
            self.send_response(estado["status"])
            self.end_headers()
            self.wfile.write(json.dumps(saida).encode())

        def log_message(self, *args):
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Falsa)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    app.config.update(ANTHROPIC_API_KEY="chave-de-teste", IA_URL=f"http://127.0.0.1:{servidor.server_port}")
    yield estado
    servidor.shutdown()
    servidor.server_close()


def com_arquivo(cliente, titulo, conteudo=b"Reajuste de 5% aprovado.", nome="a.txt"):
    r = cliente.post("/api/documentos", content_type="multipart/form-data", data={
        "titulo": titulo, "categoria": "atas", "data": "2026-11-01", "assunto": "x",
        "arquivo": (io.BytesIO(conteudo), nome)})
    assert r.status_code == 201, r.json
    return r.json["id"]


def test_ia_resumo_e_sugestoes(app, api_ia):
    editora = entrar(app, "editora")
    ident = com_arquivo(editora, "Ata salarial")
    api_ia["resposta"] = {"resumo": "Aprovou reajuste."}
    r = editora.post("/api/assistente/resumo", json={"documentoId": ident})
    assert r.status_code == 200, r.json
    assert r.json == {"resumo": "Aprovou reajuste.", "fontes": [{"documentoId": ident, "titulo": "Ata salarial"}]}
    assert "Reajuste de 5%" in json.dumps(api_ia["pedidos"][-1], ensure_ascii=False)
    assert api_ia["chave"] == "chave-de-teste"
    assert api_ia["pedidos"][-1]["model"] == "claude-haiku-5-5"

    api_ia["resposta"] = {"categoria": "inventada", "palavrasChave": ["a"], "assunto": "s", "descricao": "d"}
    s = editora.post("/api/assistente/sugestoes", json={"documentoId": ident}).json
    assert s == {"categoria": "", "palavrasChave": ["a"], "assunto": "s", "descricao": "d"}
    assert editora.get(f"/api/documentos/{ident}").json["assunto"] == "x"  # nada é gravado sozinho

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("word/document.xml", "<w:p><w:t>Conv&amp;nio DOCX</w:t></w:p>")
    docx = com_arquivo(editora, "Em Word", buffer.getvalue(), "b.docx")
    api_ia["resposta"] = {"resumo": "ok"}
    assert editora.post("/api/assistente/resumo", json={"documentoId": docx}).status_code == 200
    assert "Conv&nio DOCX" in json.dumps(api_ia["pedidos"][-1], ensure_ascii=False)
    sem = novo_documento(editora, titulo="Sem arquivo").json["id"]
    assert editora.post("/api/assistente/resumo", json={"documentoId": sem}).status_code == 400


def test_ia_nao_envia_confidencial_nem_o_que_o_usuario_nao_ve(app, api_ia):
    admin, editora, comum = (entrar(app, q) for q in ("admin", "editora", "comum"))
    segredo = com_arquivo(editora, "Sigilo salarial", b"SEGREDO-123")
    admin.put(f"/api/admin/documentos/{segredo}/classificacao", json={"classificacao": "confidencial"})
    pedir = lambda c: c.post("/api/assistente/resumo", json={"documentoId": segredo})
    assert pedir(comum).status_code == 403
    assert pedir(editora).status_code == 403  # vê o documento, mas confidencial não sai do sistema
    api_ia["resposta"] = {"resposta": "Nada.", "fontes": [segredo]}
    r = editora.post("/api/assistente/mensagens", json={"conversaId": None, "texto": "sigilo salarial?"})
    assert r.status_code == 200 and r.json["mensagem"]["fontes"] == []
    enviado = json.dumps(api_ia["pedidos"], ensure_ascii=False)
    assert "SEGREDO-123" not in enviado and "Sigilo salarial |" not in enviado
    app.config["IA_CONFIDENCIAIS"] = True  # liberado pelo sindicato: só para quem já pode ver
    api_ia["resposta"] = {"resumo": "ok"}
    assert pedir(editora).status_code == 200 and pedir(comum).status_code == 403


def test_ia_conversa_historico_e_perda_de_acesso(app, api_ia):
    admin, editora, comum = (entrar(app, q) for q in ("admin", "editora", "comum"))
    ident = com_arquivo(editora, "Ata salarial")
    api_ia["resposta"] = {"resposta": "Foi de 5%.", "fontes": [ident, 999999]}
    r = comum.post("/api/assistente/mensagens", json={"conversaId": None, "texto": "Qual o reajuste salarial?"})
    assert r.status_code == 200, r.json
    conversa = r.json["conversaId"]
    assert r.json["mensagem"]["fontes"] == [{"documentoId": ident, "titulo": "Ata salarial"}]
    assert "Reajuste de 5%" in json.dumps(api_ia["pedidos"][-1], ensure_ascii=False)
    assert comum.post("/api/assistente/mensagens", json={"conversaId": conversa, "texto": "E quando?"}).status_code == 200
    assert [m["role"] for m in api_ia["pedidos"][-1]["messages"]] == ["user", "assistant", "user"]
    assert [x["id"] for x in comum.get("/api/assistente/conversas").json] == [conversa]
    msgs = comum.get(f"/api/assistente/conversas/{conversa}").json["mensagens"]
    assert [m["papel"] for m in msgs] == ["usuario", "assistente"] * 2
    # Conversa é só de quem a criou.
    assert editora.get(f"/api/assistente/conversas/{conversa}").status_code == 404
    assert editora.post("/api/assistente/mensagens", json={"conversaId": conversa, "texto": "oi"}).status_code == 404
    admin.put(f"/api/admin/documentos/{ident}/classificacao", json={"classificacao": "confidencial"})
    msgs = comum.get(f"/api/assistente/conversas/{conversa}").json["mensagens"]
    assert "5%" not in msgs[1]["texto"] and msgs[1]["fontes"] == []


def test_ia_falhas_e_limites(app, api_ia):
    editora = entrar(app, "editora")
    ident = com_arquivo(editora, "Ata")
    api_ia["resposta"] = {"resumo": "ok"}
    pedir = lambda: editora.post("/api/assistente/resumo", json={"documentoId": ident}).status_code
    api_ia["tokens"] = 60000
    assert pedir() == 413 and not api_ia["pedidos"]  # grande demais: nem chega a ser cobrado
    api_ia["tokens"] = 100
    api_ia["status"] = 500
    assert pedir() == 503
    api_ia["status"], api_ia["stop"] = 200, "refusal"
    assert pedir() == 422
    api_ia["stop"] = "max_tokens"
    assert pedir() == 503
    api_ia["stop"] = "end_turn"
    app.config["IA_LIMITE"] = 5
    assert [pedir() for _ in range(2)] == [200, 429]
    assert editora.get("/api/documentos").status_code == 200  # o resto do sistema segue


def test_detalhe_de_usuario(app):
    admin, comum = entrar(app, "admin"), entrar(app, "comum")
    uid = id_de(admin, "comum@t.invalid")
    r = admin.get(f"/api/admin/usuarios/{uid}")
    assert r.status_code == 200 and r.json["email"] == "comum@t.invalid" and "senha_hash" not in r.json
    assert admin.get("/api/admin/usuarios/999999").status_code == 404
    assert comum.get(f"/api/admin/usuarios/{uid}").status_code == 403
