-- SINDESEI-DF | PostgreSQL | Versão 2 (acompanha a área administrativa do frontend)
-- Requer PostgreSQL 14+. Execute conectado ao banco criado para o projeto.
-- Para um banco NOVO e vazio. Não apaga nada e não altera tabelas já existentes
-- (CREATE ... IF NOT EXISTS): se você já criou o banco com a V1, rode
-- database/migrations/001_v1_para_v2.sql em vez deste arquivo.
BEGIN;

CREATE SCHEMA IF NOT EXISTS app_sindesei;
SET search_path TO app_sindesei, public;

CREATE TABLE IF NOT EXISTS departamentos (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome VARCHAR(120) NOT NULL,
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_departamentos_nome UNIQUE (nome),
    CONSTRAINT ck_departamentos_nome_nao_vazio CHECK (btrim(nome) <> '')
);

CREATE TABLE IF NOT EXISTS perfis_acesso (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    codigo VARCHAR(40) NOT NULL,
    nome VARCHAR(80) NOT NULL,
    descricao TEXT,
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_perfis_codigo UNIQUE (codigo),
    CONSTRAINT uq_perfis_nome UNIQUE (nome),
    CONSTRAINT ck_perfis_codigo_nao_vazio CHECK (btrim(codigo) <> ''),
    CONSTRAINT ck_perfis_nome_nao_vazio CHECK (btrim(nome) <> '')
);

CREATE TABLE IF NOT EXISTS permissoes (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    codigo VARCHAR(80) NOT NULL,
    descricao TEXT NOT NULL,
    CONSTRAINT uq_permissoes_codigo UNIQUE (codigo),
    CONSTRAINT ck_permissoes_codigo_nao_vazio CHECK (btrim(codigo) <> '')
);

CREATE TABLE IF NOT EXISTS perfil_permissoes (
    perfil_id BIGINT NOT NULL REFERENCES perfis_acesso(id) ON DELETE CASCADE,
    permissao_id BIGINT NOT NULL REFERENCES permissoes(id) ON DELETE CASCADE,
    PRIMARY KEY (perfil_id, permissao_id)
);

CREATE TABLE IF NOT EXISTS usuarios (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome VARCHAR(160) NOT NULL,
    email VARCHAR(254) NOT NULL,
    cpf CHAR(11),
    telefone VARCHAR(30),
    cargo VARCHAR(120),
    departamento_id BIGINT REFERENCES departamentos(id) ON DELETE SET NULL,
    perfil_id BIGINT NOT NULL REFERENCES perfis_acesso(id) ON DELETE RESTRICT,
    -- NULL = convite pendente (POST /admin/usuarios): a pessoa define a senha pelo link do e-mail.
    -- Usuário com senha_hash NULL não consegue fazer login.
    senha_hash TEXT,
    foto_storage_key TEXT,
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    email_verificado_em TIMESTAMPTZ,
    ultimo_login_em TIMESTAMPTZ,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ck_usuarios_nome_nao_vazio CHECK (btrim(nome) <> ''),
    CONSTRAINT ck_usuarios_email_nao_vazio CHECK (btrim(email) <> ''),
    CONSTRAINT ck_usuarios_cpf_digitos CHECK (cpf IS NULL OR cpf ~ '^[0-9]{11}$')
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_usuarios_email_case_insensitive ON usuarios (lower(email));
CREATE UNIQUE INDEX IF NOT EXISTS uq_usuarios_cpf ON usuarios (cpf) WHERE cpf IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_usuarios_perfil_id ON usuarios(perfil_id);
CREATE INDEX IF NOT EXISTS ix_usuarios_departamento_id ON usuarios(departamento_id);

CREATE TABLE IF NOT EXISTS categorias (
    id VARCHAR(40) PRIMARY KEY,
    nome VARCHAR(100) NOT NULL,
    descricao TEXT NOT NULL DEFAULT '',
    ativa BOOLEAN NOT NULL DEFAULT TRUE,
    ordem INTEGER NOT NULL DEFAULT 0, -- PUT /admin/categorias/ordem; menor = aparece primeiro
    criado_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_categorias_nome UNIQUE (nome),
    CONSTRAINT ck_categorias_id_formato CHECK (id ~ '^[a-z0-9][a-z0-9_-]*$'),
    CONSTRAINT ck_categorias_nome_nao_vazio CHECK (btrim(nome) <> '')
);
CREATE INDEX IF NOT EXISTS ix_categorias_ordem ON categorias(ordem, nome);

CREATE TABLE IF NOT EXISTS documentos (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    titulo VARCHAR(240) NOT NULL,
    categoria_id VARCHAR(40) NOT NULL REFERENCES categorias(id) ON UPDATE CASCADE ON DELETE RESTRICT,
    data_documento DATE NOT NULL,
    assunto VARCHAR(300) NOT NULL,
    descricao TEXT,
    classificacao VARCHAR(12) NOT NULL DEFAULT 'geral',
    criado_por BIGINT REFERENCES usuarios(id) ON DELETE SET NULL,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ck_documentos_classificacao CHECK (classificacao IN ('geral', 'confidencial')),
    CONSTRAINT ck_documentos_titulo_nao_vazio CHECK (btrim(titulo) <> ''),
    CONSTRAINT ck_documentos_assunto_nao_vazio CHECK (btrim(assunto) <> '')
);
CREATE INDEX IF NOT EXISTS ix_documentos_categoria_data ON documentos(categoria_id, data_documento DESC);
CREATE INDEX IF NOT EXISTS ix_documentos_criado_em ON documentos(criado_em DESC);
CREATE INDEX IF NOT EXISTS ix_documentos_criado_por ON documentos(criado_por);
CREATE INDEX IF NOT EXISTS ix_documentos_data ON documentos(data_documento DESC);
CREATE INDEX IF NOT EXISTS ix_documentos_classificacao ON documentos(classificacao);

CREATE TABLE IF NOT EXISTS palavras_chave (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    termo VARCHAR(100) NOT NULL,
    termo_normalizado VARCHAR(100) NOT NULL,
    CONSTRAINT uq_palavras_chave_normalizado UNIQUE (termo_normalizado),
    CONSTRAINT ck_palavras_chave_termo_nao_vazio CHECK (btrim(termo) <> '')
);

CREATE TABLE IF NOT EXISTS documento_palavras_chave (
    documento_id BIGINT NOT NULL REFERENCES documentos(id) ON DELETE CASCADE,
    palavra_chave_id BIGINT NOT NULL REFERENCES palavras_chave(id) ON DELETE CASCADE,
    PRIMARY KEY (documento_id, palavra_chave_id)
);
CREATE INDEX IF NOT EXISTS ix_documento_palavras_chave_palavra ON documento_palavras_chave(palavra_chave_id);

-- Metadados somente. O conteúdo deve ficar em armazenamento privado, nunca em pasta pública.
CREATE TABLE IF NOT EXISTS arquivos_documento (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    documento_id BIGINT NOT NULL REFERENCES documentos(id) ON DELETE CASCADE,
    nome_original VARCHAR(255) NOT NULL,
    storage_key TEXT NOT NULL,
    extensao VARCHAR(10) NOT NULL,
    mime_type VARCHAR(150),
    tamanho_bytes BIGINT NOT NULL,
    sha256 CHAR(64),
    principal BOOLEAN NOT NULL DEFAULT FALSE,
    enviado_por BIGINT REFERENCES usuarios(id) ON DELETE SET NULL,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_arquivos_storage_key UNIQUE (storage_key),
    CONSTRAINT ck_arquivos_nome_nao_vazio CHECK (btrim(nome_original) <> ''),
    CONSTRAINT ck_arquivos_extensao CHECK (extensao = lower(extensao) AND extensao ~ '^[a-z0-9]{1,10}$'),
    -- 25 MB = teto do contrato (docs/API.md). O limite efetivo, configurável de 1 a 25 MB, fica em configuracoes.
    CONSTRAINT ck_arquivos_tamanho CHECK (tamanho_bytes >= 0 AND tamanho_bytes <= 26214400),
    CONSTRAINT ck_arquivos_sha256 CHECK (sha256 IS NULL OR sha256 ~ '^[0-9a-fA-F]{64}$')
);
-- No máximo um arquivo principal por documento; documento sem arquivo também é permitido.
CREATE UNIQUE INDEX IF NOT EXISTS uq_arquivos_documento_principal
    ON arquivos_documento(documento_id) WHERE principal;
CREATE INDEX IF NOT EXISTS ix_arquivos_documento_id ON arquivos_documento(documento_id);

CREATE TABLE IF NOT EXISTS tokens_redefinicao_senha (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    usuario_id BIGINT NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    token_hash CHAR(64) NOT NULL,
    tipo VARCHAR(12) NOT NULL DEFAULT 'redefinicao', -- 'convite' = definir a primeira senha
    expira_em TIMESTAMPTZ NOT NULL,
    usado_em TIMESTAMPTZ,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_tokens_redefinicao_hash UNIQUE (token_hash),
    CONSTRAINT ck_tokens_redefinicao_tipo CHECK (tipo IN ('redefinicao', 'convite')),
    CONSTRAINT ck_tokens_redefinicao_hash CHECK (token_hash ~ '^[0-9a-fA-F]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_tokens_redefinicao_usuario_expira ON tokens_redefinicao_senha(usuario_id, expira_em);

CREATE TABLE IF NOT EXISTS auditoria (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    usuario_id BIGINT REFERENCES usuarios(id) ON DELETE SET NULL,
    documento_id BIGINT REFERENCES documentos(id) ON DELETE SET NULL,
    acao VARCHAR(60) NOT NULL,
    entidade VARCHAR(60) NOT NULL,
    entidade_id TEXT,
    entidade_nome VARCHAR(300),  -- nome do recurso na hora do evento (sobrevive à exclusão dele)
    usuario_nome VARCHAR(160),   -- nome de quem agiu na hora do evento
    detalhes JSONB NOT NULL DEFAULT '{}'::jsonb,
    ip INET,
    user_agent TEXT,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    -- códigos como 'login', 'documento.cadastro', 'documento.acesso.concessao' (ver docs/API-ADMIN.md)
    CONSTRAINT ck_auditoria_acao_formato CHECK (acao ~ '^[a-z]+(\.[a-z]+)*$'),
    CONSTRAINT ck_auditoria_entidade_nao_vazia CHECK (btrim(entidade) <> '')
);
CREATE INDEX IF NOT EXISTS ix_auditoria_usuario_data ON auditoria(usuario_id, criado_em DESC);
CREATE INDEX IF NOT EXISTS ix_auditoria_documento_data ON auditoria(documento_id, criado_em DESC);
CREATE INDEX IF NOT EXISTS ix_auditoria_acao_data ON auditoria(acao, criado_em DESC);
CREATE INDEX IF NOT EXISTS ix_auditoria_data ON auditoria(criado_em DESC);
-- Histórico de um documento mesmo depois de excluído (documento_id vira NULL, entidade_id permanece).
CREATE INDEX IF NOT EXISTS ix_auditoria_entidade ON auditoria(entidade, entidade_id, criado_em DESC);

-- A busca da API usa ILIKE (sem extensões). Para grandes volumes, medir e considerar
-- pg_trgm ou full-text search antes de criar índices específicos.


-- =====================================================================
-- NOVO NA V2 (acompanha o frontend com área administrativa)
-- =====================================================================

-- Grupos de usuários. O front só LISTA grupos (docs/API-ADMIN.md); o cadastro
-- de grupos e membros está fora do escopo do front, mas as tabelas são necessárias
-- para autorizar documentos confidenciais por grupo.
CREATE TABLE IF NOT EXISTS grupos (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome VARCHAR(120) NOT NULL,
    descricao TEXT NOT NULL DEFAULT '',
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_grupos_nome UNIQUE (nome),
    CONSTRAINT ck_grupos_nome_nao_vazio CHECK (btrim(nome) <> '')
);

CREATE TABLE IF NOT EXISTS grupo_membros (
    grupo_id BIGINT NOT NULL REFERENCES grupos(id) ON DELETE CASCADE,
    usuario_id BIGINT NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (grupo_id, usuario_id)
);
CREATE INDEX IF NOT EXISTS ix_grupo_membros_usuario ON grupo_membros(usuario_id);

-- Autorizações para ver documentos CONFIDENCIAIS: a um usuário OU a um grupo,
-- com prazo opcional (valida_ate; NULL = sem prazo). O servidor decide se vale
-- (valida_ate IS NULL OR valida_ate >= CURRENT_DATE).
CREATE TABLE IF NOT EXISTS documento_autorizacoes (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    documento_id BIGINT NOT NULL REFERENCES documentos(id) ON DELETE CASCADE,
    usuario_id BIGINT REFERENCES usuarios(id) ON DELETE CASCADE,
    grupo_id BIGINT REFERENCES grupos(id) ON DELETE CASCADE,
    valida_ate DATE,
    concedido_por BIGINT REFERENCES usuarios(id) ON DELETE SET NULL,
    concedido_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    -- exatamente um destinatário: usuário OU grupo
    CONSTRAINT ck_autorizacoes_um_destinatario CHECK ((usuario_id IS NULL) <> (grupo_id IS NULL))
);
-- Impede autorização duplicada (a API responde 409).
CREATE UNIQUE INDEX IF NOT EXISTS uq_autorizacoes_documento_usuario
    ON documento_autorizacoes(documento_id, usuario_id) WHERE usuario_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_autorizacoes_documento_grupo
    ON documento_autorizacoes(documento_id, grupo_id) WHERE grupo_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_autorizacoes_usuario ON documento_autorizacoes(usuario_id) WHERE usuario_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_autorizacoes_grupo ON documento_autorizacoes(grupo_id) WHERE grupo_id IS NOT NULL;

-- Favoritos individuais (PUT/DELETE /favoritos/:documentoId).
CREATE TABLE IF NOT EXISTS favoritos (
    usuario_id BIGINT NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    documento_id BIGINT NOT NULL REFERENCES documentos(id) ON DELETE CASCADE,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (usuario_id, documento_id)
);
CREATE INDEX IF NOT EXISTS ix_favoritos_documento ON favoritos(documento_id);

-- Limite de tentativas de login e de senha. "chave" é um hash, sem e-mail nem IP.
CREATE TABLE IF NOT EXISTS tentativas (
    chave CHAR(64) NOT NULL,
    criada_em TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS ix_tentativas_chave ON tentativas(chave, criada_em);
CREATE INDEX IF NOT EXISTS ix_tentativas_data ON tentativas(criada_em);

-- Configurações gerais (GET/PUT /admin/configuracoes). Linha única (id sempre TRUE).
-- Autenticação, armazenamento e infraestrutura NÃO ficam aqui (docs/API-ADMIN.md).
CREATE TABLE IF NOT EXISTS configuracoes (
    id BOOLEAN PRIMARY KEY DEFAULT TRUE,
    limite_upload_mb INTEGER NOT NULL DEFAULT 25,
    tipos_arquivo TEXT[] NOT NULL DEFAULT ARRAY['pdf','doc','docx','xls','xlsx','txt','png','jpg','jpeg','zip'],
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    atualizado_por BIGINT REFERENCES usuarios(id) ON DELETE SET NULL,
    CONSTRAINT ck_configuracoes_linha_unica CHECK (id),
    CONSTRAINT ck_configuracoes_limite CHECK (limite_upload_mb BETWEEN 1 AND 25),
    CONSTRAINT ck_configuracoes_tipos CHECK (
        cardinality(tipos_arquivo) > 0
        AND array_to_string(tipos_arquivo, ',') ~ '^[a-z0-9]+(,[a-z0-9]+)*$')
);
INSERT INTO configuracoes (id) VALUES (TRUE) ON CONFLICT (id) DO NOTHING;

-- Assistente IA: histórico por usuário (GET /assistente/conversas e /conversas/:id).
-- Resumos e sugestões de metadados NÃO são persistidos (a IA nunca grava sozinha).
CREATE TABLE IF NOT EXISTS assistente_conversas (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    usuario_id BIGINT NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    titulo VARCHAR(200) NOT NULL,
    criada_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    atualizada_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ck_assistente_conversas_titulo CHECK (btrim(titulo) <> '')
);
CREATE INDEX IF NOT EXISTS ix_assistente_conversas_usuario ON assistente_conversas(usuario_id, atualizada_em DESC);

CREATE TABLE IF NOT EXISTS assistente_mensagens (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversa_id BIGINT NOT NULL REFERENCES assistente_conversas(id) ON DELETE CASCADE,
    papel VARCHAR(12) NOT NULL,
    texto TEXT NOT NULL,
    criada_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ck_assistente_mensagens_papel CHECK (papel IN ('usuario', 'assistente')),
    CONSTRAINT ck_assistente_mensagens_texto CHECK (btrim(texto) <> ''),
    -- o contrato limita a pergunta do usuário a 2000 caracteres
    CONSTRAINT ck_assistente_mensagens_limite CHECK (papel <> 'usuario' OR char_length(texto) <= 2000)
);
CREATE INDEX IF NOT EXISTS ix_assistente_mensagens_conversa ON assistente_mensagens(conversa_id, criada_em, id);

-- Fontes citadas pela IA. O título vem do JOIN com documentos (não é copiado), e a
-- fonte some se o documento for excluído. Ao exibir o histórico, o backend deve
-- filtrar fontes que o usuário não pode mais ver (fn_usuario_pode_ver_documento).
CREATE TABLE IF NOT EXISTS assistente_mensagem_fontes (
    mensagem_id BIGINT NOT NULL REFERENCES assistente_mensagens(id) ON DELETE CASCADE,
    documento_id BIGINT NOT NULL REFERENCES documentos(id) ON DELETE CASCADE,
    trecho TEXT,
    PRIMARY KEY (mensagem_id, documento_id)
);
CREATE INDEX IF NOT EXISTS ix_assistente_fontes_documento ON assistente_mensagem_fontes(documento_id);

-- Regra única de visibilidade: documento geral, criado pelo próprio usuário, ou confidencial com autorização
-- vigente para o usuário (direta ou por grupo ativo do qual ele é membro).
-- NÃO considera perfil/permissão (ex.: se administrador vê tudo): essa decisão
-- fica no backend. Use nas listas, buscas, contadores, detalhe, downloads e IA.
CREATE OR REPLACE FUNCTION fn_usuario_pode_ver_documento(p_usuario_id BIGINT, p_documento_id BIGINT)
RETURNS BOOLEAN
LANGUAGE sql STABLE
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM documentos d
        WHERE d.id = p_documento_id
          AND (
            d.classificacao = 'geral'
            OR d.criado_por = p_usuario_id  -- quem criou o documento sempre o vê
            OR EXISTS (
                SELECT 1
                FROM documento_autorizacoes a
                WHERE a.documento_id = d.id
                  AND (a.valida_ate IS NULL OR a.valida_ate >= CURRENT_DATE)
                  AND (
                    a.usuario_id = p_usuario_id
                    OR a.grupo_id IN (
                        SELECT gm.grupo_id
                        FROM grupo_membros gm
                        JOIN grupos g ON g.id = gm.grupo_id AND g.ativo
                        WHERE gm.usuario_id = p_usuario_id
                    )
                  )
            )
          )
    );
$$;

COMMIT;
