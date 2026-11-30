# Backend (Flask)

## Como rodar (na raiz do repositório)

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # preencha SECRET_KEY e DATABASE_URL

createdb -U postgres sindesei_documentos
psql -U postgres -d sindesei_documentos -v ON_ERROR_STOP=1 -f database/schema.sql
psql -U postgres -d sindesei_documentos -v ON_ERROR_STOP=1 -f database/seed.sql
# Banco V2 que já existia: rode a migração 002 e depois: flask --app backend.app atualizar-banco

flask --app backend.app criar-admin
flask --app backend.app run
```

Acrescente ao `.gitignore`: `.env`, `.venv/`, `storage/`, `__pycache__/`.

## Testes

Use um banco **descartável**: os testes apagam o schema `app_sindesei`.

```bash
createdb -U postgres sindesei_teste
TEST_DATABASE_URL=postgresql://postgres:SENHA@localhost/sindesei_teste pytest
```

Sem `TEST_DATABASE_URL`, os testes são pulados (aparecem como *skipped*, não como aprovados).

## Rotas (prefixo `/api`)

| Rota | Permissão |
|---|---|
| `POST /auth/login` `{email, senha}`, `/auth/logout` | aberta |
| `POST /auth/recuperar` `{email}`, `/auth/redefinir` `{token, senha}` | aberta |
| `GET/PATCH /me`, `POST /me/senha` `{senhaAtual, novaSenha}`, `POST/GET /me/foto` (PNG/JPG, até 5 MB) | login |
| `GET /categorias` (`?incluirInativas=1` só com `configuracoes:administrar`), `/documentos`, `/documentos/:id`, `/documentos/:id/download[?inline=1]`, `/documentos/:id/arquivos/:arqId/download` | `documentos:visualizar` |
| `POST /documentos` | `documentos:cadastrar` |
| `PATCH` (ou `POST`) `/documentos/:id` | `documentos:editar` (classificação: `documentos:permissoes`) |
| `DELETE /documentos/:id` | `documentos:excluir` |
| `PUT/DELETE /favoritos/:id` | `documentos:visualizar` |
| `GET /admin/resumo` (qualquer permissão administrativa), `GET /admin/usuarios` (com só `documentos:permissoes`: apenas `id`, `nome`, `email` de ativos), `POST /admin/usuarios`, `PATCH /admin/usuarios/:id`, `POST .../bloquear`, `.../reativar` | `usuarios:gerenciar` |
| `GET /admin/perfis`, `PUT /admin/perfis/:id/permissoes` `{permissoes}` | `usuarios:gerenciar` |
| `GET/POST /admin/categorias`, `PATCH /admin/categorias/:id`, `PUT /admin/categorias/ordem` `{ids}` | `configuracoes:administrar` |
| `GET/PUT /admin/configuracoes` | `configuracoes:administrar` |
| `GET /admin/auditoria` | `auditoria:consultar` |
| `GET /admin/documentos`, `.../:id/acesso`, `PUT .../:id/classificacao` | `documentos:permissoes` |
| `POST/PATCH/DELETE /admin/documentos/:id/autorizacoes[/:aut]` `{tipo, sujeitoId, validaAte}` | `documentos:permissoes` |
| `GET /admin/grupos` | `documentos:permissoes` ou `usuarios:gerenciar` |
| `POST /admin/grupos`, `PATCH /admin/grupos/:id`, `GET/PUT/DELETE .../membros[/:usuarioId]` | `usuarios:gerenciar` |

Filtros de `GET /documentos`: `busca, categoria, tipo, de, ate, responsavel, classificacao, favoritos, ordem` (`recentes`, `antigos`, `nome_asc`, `nome_desc`, `relevancia`), `limite`, `pagina` ou `deslocamento`.
Listas: `{itens, total, pagina, limite, totalPaginas}`. Upload: `multipart/form-data`, arquivo no campo `arquivo`. Erros: `{"mensagem": "...", "campos": {...}}` (o front lê `mensagem`). `/assistente/*` responde 501 `ENDPOINT_NAO_IMPLEMENTADO` enquanto não houver `ANTHROPIC_API_KEY` (ver `docs/IA.md`). Senha: 8 a 128 caracteres, com número e caractere especial (igual ao front).

## Alinhamento com o front (`docs/API.md` e `docs/API-ADMIN.md`)

Conferido rota a rota contra `frontend/assets/js/api.js` e os dois contratos, e rodado com as telas reais no navegador (login, documentos, cadastro com upload, download, todas as páginas do admin): sem erro de JavaScript e sem chamada falha, exceto o Assistente IA (501 esperado).

Para ligar o front: em `frontend/assets/js/config.js` use `USE_MOCK: false` e `API_BASE: "/api"` e rode o backend com `FRONTEND_DIR=frontend` (mesma origem). O cookie é `SameSite=Lax`: com o front em outro domínio (ex.: GitHub Pages) o navegador não envia o cookie nas chamadas; nesse caso hospede front e API juntos.

Diferenças deliberadas em relação ao contrato:
- Anexos: o backend aceita um arquivo principal por documento; `arquivos` traz só ele (o front também só cadastra o principal).
- Autorização por usuário/grupo e confidenciais seguem `API-ADMIN.md`; `GET /admin/documentos` e as rotas de cadastro de grupos são extensões do backend.

## Limite de tentativas, antivírus e e-mail

**Limite de tentativas.** 5 em 15 minutos, contadas na tabela `tentativas` (vale para todos os processos e sobrevive a reinícios). Em banco que já existe, rode uma vez, **antes** de usar o login:

```bash
flask --app backend.app atualizar-banco
```

**Antivírus (ClamAV).** Desligado enquanto `CLAMAV_HOST` estiver vazio. Para ligar:

1. Instale o ClamAV (https://www.clamav.net/downloads).
2. Crie `freshclam.conf` e `clamd.conf` a partir dos modelos em `conf_examples` e apague a linha `Example` dos dois (https://docs.clamav.net/manual/Usage/Configuration.html).
3. No `clamd.conf`, habilite `TCPSocket 3310` e `TCPAddr 127.0.0.1`.
4. Rode `freshclam` para baixar as assinaturas e deixe o `clamd` rodando.
5. No `.env`: `CLAMAV_HOST=127.0.0.1`. Reinicie o servidor e rode `flask --app backend.app testar-antivirus`.

Vale para documentos e fotos de perfil. Ligado e fora do ar, o envio é recusado (erro 503). O `clamd` consome bastante memória; confira se o computador ou servidor comporta. Mantenha `StreamMaxLength` em pelo menos 25M e as assinaturas atualizadas. Arquivos enviados antes de ligar não são verificados.

**E-mail (exemplo com Brevo).** No `.env`:

```
SMTP_HOST=smtp-relay.brevo.com
SMTP_PORT=587
SMTP_USER=login mostrado na aba SMTP do Brevo
SMTP_PASSWORD=chave SMTP (não é a chave de API)
SMTP_FROM=remetente verificado na sua conta
```

Depois rode `flask --app backend.app testar-email seu@email.com`. Use a porta 587 (STARTTLS); a 465 não é suportada.

## Ainda não feito

- Assistente IA testado com a API real (os testes usam uma simulada; ver `docs/IA.md`).
- Envio de e-mail testado com um SMTP real (use `testar-email`).
- Antivírus testado com um ClamAV real (os testes usam um servidor que o imita).
- Publicação: use um servidor WSGI com HTTPS, não o `flask run`. Atrás de proxy, configure o `ProxyFix` para o IP real.
