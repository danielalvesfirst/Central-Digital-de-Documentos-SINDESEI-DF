# Banco de dados PostgreSQL — SINDESEI-DF (V2)

Camada PostgreSQL da Central Digital de Documentos. A V2 acompanha o frontend com área administrativa, favoritos, documentos confidenciais e Assistente IA (contratos em `docs/API.md` e `docs/API-ADMIN.md`). O backend ainda não existe: o banco guarda dados e regras de integridade; **autenticação e autorização continuam sendo da API**.

Requisitos: PostgreSQL 14 ou superior, sem extensões. Tudo fica no schema `app_sindesei`. Validado em PostgreSQL 16 (ver "Testes").

## Arquivos

| Arquivo | Para quê |
|---|---|
| `schema.sql` | Estrutura completa (V2) para um banco **novo**: 21 tabelas, 1 função, restrições e índices. |
| `migrations/001_v1_para_v2.sql` | Atualiza um banco que já foi criado com a **V1**, sem perder dados. |
| `seed.sql` | Dados de referência: departamentos, perfis, permissões, 8 categorias, documentos fictícios, configuração padrão. Sem usuários. |
| `seed-dev.sql` | Só desenvolvimento: 3 usuários fictícios (sem senha), 1 grupo, 1 autorização, 1 favorito. |
| `queries.sql` | Consultas de referência para cada endpoint (leituras executáveis; escritas como modelo comentado). |
| `tests.sql` | 76 verificações automáticas (estrutura, restrições, visibilidade, exclusões). Termina com `ROLLBACK`. |

## Como executar

Banco novo (crie o banco uma única vez e rode na raiz do repositório):

```bash
createdb -U postgres sindesei_documentos
psql -U postgres -d sindesei_documentos -v ON_ERROR_STOP=1 -f database/schema.sql
psql -U postgres -d sindesei_documentos -v ON_ERROR_STOP=1 -f database/seed.sql
psql -U postgres -d sindesei_documentos -v ON_ERROR_STOP=1 -f database/seed-dev.sql   # opcional (desenvolvimento)
```

Banco já na V2: rode `migrations/002_criador_ve_confidencial.sql`. Quem vem da V1 roda a 001 e depois a 002. Em todos os casos de banco já existente, rode também `migrations/003_limite_de_tentativas.sql` (ou `flask --app backend.app atualizar-banco`).

Banco que já estava na V1 (faça `pg_dump` antes):

```bash
psql -U postgres -d sindesei_documentos -v ON_ERROR_STOP=1 -f database/migrations/001_v1_para_v2.sql
psql -U postgres -d sindesei_documentos -v ON_ERROR_STOP=1 -f database/seed.sql   # cria as permissões e perfis novos
```

No pgAdmin: abra o Query Tool no banco, cole o conteúdo do arquivo e execute (F5). `queries.sql` usa comandos `\set` do `psql`; no pgAdmin, troque `:variavel` pelo valor.

`schema.sql` não apaga nem altera tabelas existentes; para recomeçar do zero em desenvolvimento, use `DROP SCHEMA app_sindesei CASCADE;` e rode de novo. **Nunca em produção.**
Não rode `seed.sql` de novo em produção depois que a administração editar permissões: o perfil voltaria à matriz padrão.

## Testes

```bash
psql -U postgres -d sindesei_documentos -v ON_ERROR_STOP=1 -f database/tests.sql
```

Cada linha `OK` é uma verificação. Se algo falhar, a execução para com `FALHOU - <descrição>`. O arquivo cria os próprios dados e desfaz tudo no fim (`ROLLBACK`), então pode rodar com ou sem seed.
Cobre: 21 tabelas, e-mail/CPF únicos, senha nula (convite), categoria com documentos não apagável, um só arquivo principal, teto de 25 MB, visibilidade de confidenciais (grupo, usuário, prazo vencido, grupo inativo, reclassificação), autorizações duplicadas, favoritos, exclusão física com preservação da auditoria, tokens de uso único, configurações e cascatas.

Resultado da validação desta versão (PostgreSQL 16): `schema.sql` em banco novo, migração a partir da V1 (inclusive rodada duas vezes), seeds repetidos e `tests.sql` passaram. O banco migrado e o banco criado do zero têm estrutura idêntica (comparados com `pg_dump`).

## O que mudou da V1 para a V2

| Necessidade do frontend novo | Mudança no banco |
|---|---|
| Documentos confidenciais (`classificacao`) | `documentos.classificacao` (`geral`/`confidencial`, padrão `geral`) |
| Autorizar usuário ou grupo, com prazo | `documento_autorizacoes` (um destinatário por linha, sem duplicatas) |
| Lista e busca de grupos | `grupos`, `grupo_membros` |
| Quem pode ver o quê | função `fn_usuario_pode_ver_documento(usuario, documento)` |
| Favoritos individuais | `favoritos` |
| Ordenar categorias, criar categorias | `categorias.ordem`; `id` com formato `[a-z0-9_-]` |
| Convite de usuário (define a senha depois) | `usuarios.senha_hash` pode ser `NULL`; `tokens_redefinicao_senha.tipo` (`redefinicao`/`convite`) |
| Bloquear/reativar | já existia: `usuarios.ativo` (`bloqueado` = `ativo = false`) |
| Tela de configurações | `configuracoes` (linha única: limite 1–25 MB, tipos de arquivo) |
| Auditoria com recurso e nome, filtros | `auditoria.entidade_nome`, `usuario_nome` (nomes sobrevivem à exclusão), índices por recurso e data, formato do código da ação |
| Assistente IA (histórico de conversas) | `assistente_conversas`, `assistente_mensagens`, `assistente_mensagem_fontes` |
| Permissões do frontend | `seed.sql`: 8 códigos de `API-ADMIN.md`. `documentos:consultar` virou `documentos:visualizar`; `categorias:consultar` saiu (o front não usa) |
| Perfis do requisito | `administrador`, `usuario_comum` (+ `editor` de exemplo). `visualizador` deixou de ser semeado |
| Limite de upload | `arquivos_documento.tamanho_bytes` ≤ 25 MB (25 MB = teto do contrato) |
| CPF | passou a ser único (quando informado) |

## Modelo

```text
departamentos 1 ─── N usuarios N ─── 1 perfis_acesso N ─── N permissoes (perfil_permissoes)
usuarios N ─── N grupos (grupo_membros)
categorias 1 ─── N documentos N ─── 0..1 usuarios (criador)
documentos 1 ─── N arquivos_documento            (no máximo 1 principal; arquivo é opcional)
documentos N ─── N palavras_chave (documento_palavras_chave)
documentos 1 ─── N documento_autorizacoes ─── (1 usuario | 1 grupo)
usuarios N ─── N documentos (favoritos)
usuarios 1 ─── N tokens_redefinicao_senha
usuarios 1 ─── N assistente_conversas 1 ─── N assistente_mensagens N ─── N documentos (fontes)
auditoria: sem FK obrigatória (guarda ids e nomes em texto para sobreviver a exclusões)
configuracoes: linha única
```

## Regras do banco que a API deve conhecer

- **Visibilidade**: use `fn_usuario_pode_ver_documento` em listas, busca, **contadores (`total` de `/categorias`)**, detalhe, downloads, favoritos e fontes da IA. Documento geral: todos veem. Confidencial: quem criou o documento sempre vê; os demais, só com autorização vigente (`valida_ate` vazio ou ≥ hoje; prazo inclusivo), direta ou por grupo **ativo** do qual a pessoa seja membro. A função não olha perfil, de propósito: **o administrador gerencia o acesso, mas não abre confidencial sem estar autorizado** (decisão do SINDESEI). Só a listagem administrativa de documentos (`queries.sql` A2 com `listar_todos = true`) mostra os confidenciais, e apenas os metadados (título, classificação, quantos autorizados), para permitir classificar e conceder acesso. Detalhe, download, busca comum, totais e IA seguem a visibilidade normal (403 sem autorização). Se o administrador precisar ler um confidencial, ele se autoriza, e isso fica na auditoria.
- **Reclassificar para `geral` não apaga autorizações**; elas ficam sem efeito e voltam a valer se o documento virar confidencial de novo.
- **Datas**: `CURRENT_DATE` usa o fuso do servidor PostgreSQL. Configure o fuso (`America/Sao_Paulo`) para o prazo virar à meia-noite de Brasília.
- **Excluir documento** apaga no banco: metadados dos arquivos, palavras-chave, autorizações, favoritos e fontes da IA. **Não apaga o arquivo físico**: o backend remove do armazenamento privado, com retentativas. Registre a auditoria (com `entidade_nome`) antes de excluir.
- **Auditoria**: só o servidor grava; o front só lê. Histórico de documento excluído: `entidade = 'documento' AND entidade_id = '<id>'`. `detalhes` é JSONB; o front hoje mostra um texto simples, então escolha um formato e use sempre.
- **Usuário**: criar pelo admin = linha sem senha + token `convite`. Quem tem `senha_hash NULL` ou `ativo = false` não entra (ver `queries.sql` C3). A regra "não bloquear o último administrador" é do backend (consulta D4).
- **E-mail/CPF repetidos** viram erro `23505`: responda 409. Normalize o e-mail (`lower(btrim())`) e grave o CPF só com dígitos.
- **Departamento**: o front manda texto; o banco tem a tabela `departamentos`. Resolva por nome (`INSERT ... ON CONFLICT (nome)`, modelo em D3).
- **Categorias**: o backend gera o `id` (slug do nome). Desativar não desvincula documentos, e documento de categoria desativada continua aparecendo nas listas.
- **Configurações**: `PUT` aceita limite 1–25 e extensões minúsculas, sem ponto. O banco não aplica o limite sozinho: o backend e o servidor web devem aplicá-lo.
- **Busca**: `ILIKE` em título, assunto, palavras-chave e nome da categoria (sem extensões). Para volumes maiores, medir e avaliar `pg_trgm`. Escape `%`, `_` e `\` do termo digitado.
- **Sessões**: o banco não tem tabela de sessões; depende da tecnologia escolhida. Em produção, não use sessão em memória com várias instâncias.
- O backend deve conectar com um usuário próprio do banco, credenciais por variável de ambiente, consultas parametrizadas, e **o banco não deve ficar exposto à internet**. Nunca devolva `senha_hash`, `token_hash`, `storage_key` nem CPF completo.

## Endpoints x tabelas

| Endpoint | Tabelas / consulta de referência |
|---|---|
| `POST /auth/login`, `/logout` | `usuarios` (C3) |
| `POST /auth/recuperar`, `/redefinir`; convite | `usuarios`, `tokens_redefinicao_senha` (C4–C5) |
| `GET/PATCH /me`, `POST /me/foto`, `/me/senha` | `usuarios`, `departamentos`, `perfis_acesso`, `perfil_permissoes`, `permissoes` (C1–C2) |
| `GET /categorias` | `categorias`, `documentos` (A1) |
| `GET /documentos`, `/documentos/:id` | `documentos`, `categorias`, `usuarios`, `palavras_chave`, `arquivos_documento`, `favoritos` (A2–A5) |
| `POST/PATCH/DELETE /documentos` | documentos, palavras-chave e arquivos, em transação (A7) |
| Downloads | `arquivos_documento` + visibilidade (A5) |
| `PUT/DELETE /favoritos/:id` | `favoritos` (B) |
| `GET /admin/resumo`, `/usuarios`, `/perfis` | D1, D2, D5 |
| `POST/PATCH /admin/usuarios`, bloquear/reativar | D3, D4 |
| `PUT /admin/perfis/:id/permissoes` | D6 |
| `/admin/categorias*` | D7 |
| `GET /admin/auditoria` | D8 |
| `GET/PUT /admin/configuracoes` | D9 |
| `/admin/documentos/:id/acesso`, `classificacao`, `autorizacoes*`, `/admin/grupos` | E1–E4 |
| `/assistente/*` | F1–F3 |

## Pendências para decidir com o grupo / SINDESEI

1. ~~Administrador abre confidenciais?~~ **Decidido: apenas gerencia o acesso** (ver "Regras do banco").
2. ~~O criador vê o próprio confidencial?~~ **Decidido: sim** (migração `002_criador_ve_confidencial.sql`).
3. Matriz de perfis, LGPD, retenção e backup: proposta em `docs/POLITICAS.md`, a validar com o SINDESEI.
4. ~~Limite de upload~~ **25 MB**. Grupos e membros: cadastrados pela API (`/admin/grupos`); falta a tela.

## Não envie ao GitHub

`.env`, senhas, tokens, cópias do banco (`*.dump`, `*.backup`, `pg_dump` com dados reais), arquivos reais dos documentos e qualquer credencial de conexão.
