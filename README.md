# Central Digital de Documentos | SINDESEI-DF

Sistema para guardar, buscar e controlar o acesso aos documentos do sindicato. Este guia é para quem vai instalar e colocar o sistema em funcionamento.

**Tecnologias:** Python (Flask), PostgreSQL e HTML, CSS e JavaScript. O mesmo servidor entrega as telas e a API.

**O que vem na entrega:** documentos, busca, controle de acesso, administração, auditoria e o Assistente de IA, que vem **desligado** e é ativado com uma chave de API paga por uso. Servidor, domínio e IA são contratados depois (seção 6).

## 1. Requisitos

- Python 3.13 ou superior
- PostgreSQL 14 ou superior
- Opcionais: conta SMTP (envio de e-mail) e ClamAV (antivírus)

## 2. Instalação

Os comandos são executados na pasta raiz do projeto (a que tem `backend`, `database` e `frontend`).

### 2.1 Ambiente Python

Windows (PowerShell):

```powershell
python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### 2.2 Configuração (`.env`)

Gere a chave secreta com `python -c "import secrets; print(secrets.token_hex(32))"` e preencha o `.env`. Ele contém senhas: **não envie ao GitHub**.

| Variável | Para que serve | Desenvolvimento | Produção |
|---|---|---|---|
| `SECRET_KEY` | Protege a sessão (mínimo 32 caracteres) | chave gerada | outra chave gerada |
| `DATABASE_URL` | Conexão com o banco | `postgresql://postgres:SENHA@localhost:5432/sindesei_documentos` | dados do servidor |
| `STORAGE_DIR` | Pasta dos arquivos enviados | `storage` | caminho absoluto, fora da área pública |
| `FRONTEND_DIR` | Pasta das telas | `frontend` | `frontend` |
| `ORIGENS_PERMITIDAS` | Só se as telas rodarem em outro endereço | vazio | vazio |
| `API_PREFIX` | Prefixo da API | `/api` | `/api` |
| `COOKIE_SECURE` | Cookie só por HTTPS | `0` | `1` |
| `SESSAO_HORAS` | Duração da sessão | `8` | `8` |
| `APP_URL` | Endereço usado nos links por e-mail | `http://localhost:5000` | `https://seu-dominio` |
| `LINK_SENHA` | Caminho da tela de senha | `/senhanova.html?token={token}` | igual |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Envio de e-mail (STARTTLS, porta 587) | opcional | obrigatório para convites |
| `LOG_LINKS_SENHA` | Mostra o link de senha no terminal quando não há SMTP | `1` | `0` |
| `CLAMAV_HOST`, `CLAMAV_PORT` | Antivírus (vazio = desligado) | opcional | recomendado |
| `ANTHROPIC_API_KEY` e `IA_*` | Assistente de IA (vazio = desligado; ver `docs/IA.md`) | opcional | opcional |

Se a senha do banco tiver `@` ou `#`, escreva `%40` ou `%23` na `DATABASE_URL`.

### 2.3 Banco de dados (instalação nova)

No Windows, se `psql` não for reconhecido, acrescente a pasta `bin` do PostgreSQL ao PATH (ajuste o número da versão): `$env:Path += ";C:\Program Files\PostgreSQL\18\bin"`.

```bash
createdb -U postgres sindesei_documentos
psql -U postgres -d sindesei_documentos -v ON_ERROR_STOP=1 -f database/schema.sql
psql -U postgres -d sindesei_documentos -v ON_ERROR_STOP=1 -f database/seed.sql
```

O `seed.sql` cria perfis, permissões, categorias e **documentos fictícios**; apague-os antes do uso real. Não rode `seed-dev.sql` em produção.

**Banco que já existia:** faça backup, siga `database/README.md` e rode `flask --app backend.app atualizar-banco`.

### 2.4 Administrador e execução

```bash
flask --app backend.app criar-admin
flask --app backend.app run
```

A senha precisa ter de 8 a 128 caracteres, com número e caractere especial. Acesse http://localhost:5000.

Confira se `frontend/assets/js/config.js` está com `USE_MOCK: false` e `API_BASE: "/api"`.

## 3. E-mail e antivírus

O passo a passo está em `docs/BACKEND.md`. Para conferir a configuração:

```bash
flask --app backend.app testar-email destinatario@exemplo.com
flask --app backend.app testar-antivirus
```

Para as mensagens não caírem no spam, use um domínio próprio autenticado no provedor (SPF, DKIM e DMARC).

## 4. Colocar em produção

Esta parte **ainda não foi testada** pela equipe.

1. **Não use `flask run`.** Instale um servidor WSGI:
   - Linux: `pip install gunicorn` e `gunicorn -w 2 --threads 4 --timeout 120 -b 127.0.0.1:8000 "backend.app:create_app()"`
   - Windows: `pip install waitress` e `waitress-serve --listen=127.0.0.1:8000 --call backend.app:create_app`
2. **Use HTTPS**, com um proxy (Nginx, por exemplo) na frente, repassando o cabeçalho `Host`. Aceite no proxy envios de pelo menos 26 MB (no Nginx, `client_max_body_size 26m;`).
3. **Configure o IP real atrás do proxy.** Sem isso, todos parecem vir do mesmo endereço, o que afeta a auditoria e o limite de tentativas. Em `backend/app.py`, dentro de `create_app`, antes do `return app`:
   ```python
   from werkzeug.middleware.proxy_fix import ProxyFix
   app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
   ```
   Use somente se houver exatamente um proxy na frente.
4. Ajuste o `.env` conforme a coluna "Produção".
5. Programe o backup do banco **e** da pasta `STORAGE_DIR` (ver `docs/POLITICAS.md`).

## 5. Testes

Use um banco **descartável**: os testes apagam o schema `app_sindesei`. **Nunca aponte para o banco real.**

```powershell
createdb -U postgres sindesei_teste
$env:TEST_DATABASE_URL = "postgresql://postgres:SENHA@localhost:5432/sindesei_teste"
pytest
```

No Linux: `TEST_DATABASE_URL=postgresql://postgres:SENHA@localhost/sindesei_teste pytest`.

## 6. Itens pagos: como implementar depois de contratar

Os valores estão no documento de orçamento entregue à parte.

### 6.1 Servidor

1. Contrate um servidor Linux (referência: 1 vCPU, 4 GB de RAM, 50 GB).
2. Instale Python e PostgreSQL e siga a seção 2.
3. Siga a seção 4 para o servidor WSGI, HTTPS e backup.
4. Se for usar o ClamAV no mesmo servidor, confirme antes se a memória é suficiente.

### 6.2 Domínio

1. Registre o domínio (ou use um subdomínio que o sindicato já tenha).
2. Aponte o DNS para o IP do servidor e emita o certificado HTTPS (Let's Encrypt é gratuito).
3. No `.env`, ajuste `APP_URL=https://seu-dominio` e `COOKIE_SECURE=1`.
4. Autentique o domínio no provedor de e-mail (SPF, DKIM e DMARC) e atualize `SMTP_FROM`.

### 6.3 Assistente de IA (opcional)

O código está pronto e desligado. Ele foi testado com uma API simulada, **ainda não com a real**.

1. Aprove com o sindicato o envio de documentos a um serviço externo (confidenciais ficam de fora por padrão).
2. Crie a chave na Anthropic e defina um limite de gasto.
3. Preencha `ANTHROPIC_API_KEY` no `.env`.
4. Rode `flask --app backend.app testar-ia` e reinicie o servidor.
5. Valide as respostas com documentos fictícios antes do uso real.

Detalhes, prompts e limites: `docs/IA.md`.

### 6.4 Outras evoluções

- Aplicação automática da retenção de dados (LGPD), depois de aprovada.
- Vários arquivos por documento.
- Decidir se o administrador pode se autorizar a ver documentos confidenciais (hoje pode, e fica na auditoria).
- Banco vindo da versão 1: testar a migração com uma cópia dos dados.

## 7. Mais informações

- `docs/BACKEND.md`: rotas, limite de tentativas, antivírus e e-mail
- `docs/API.md` e `docs/API-ADMIN.md`: contratos da API
- `docs/IA.md`: integração de IA e prompts
- `docs/POLITICAS.md`: perfis, privacidade, retenção e backup (proposta)
- `database/README.md`: estrutura do banco

## Demonstração das telas

https://danielalvesfirst.github.io/Central-Digital-de-Documentos-SINDESEI-DF/frontend/

O GitHub Pages publica só as telas, sem o servidor e o banco.
