-- SINDESEI-DF | Migração 001: V1 -> V2
-- Para quem JÁ criou o banco com o schema.sql antigo (V1) e quer manter os dados.
-- Em banco novo, use schema.sql (V2) direto.
-- Faça backup antes (pg_dump). Rode UMA vez, no banco que contém o schema app_sindesei:
--   psql -U postgres -d <banco> -v ON_ERROR_STOP=1 -f database/migrations/001_v1_para_v2.sql
-- Tudo roda em uma transação: se algo falhar, nada é alterado.
BEGIN;

SET search_path TO app_sindesei, public;

-- usuarios: convite sem senha e CPF único ---------------------------------
ALTER TABLE usuarios ALTER COLUMN senha_hash DROP NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_usuarios_cpf ON usuarios (cpf) WHERE cpf IS NOT NULL;

-- categorias: ordem manual e formato do id ----------------------------------
ALTER TABLE categorias ADD COLUMN IF NOT EXISTS ordem INTEGER NOT NULL DEFAULT 0;
-- Ordem inicial: a mesma dos chips do frontend; categorias extras vão depois, por data de criação.
UPDATE categorias c
SET ordem = r.pos
FROM (
    SELECT id, ROW_NUMBER() OVER (
        ORDER BY array_position(
                     ARRAY['atas','comunicacao','convencoes','administrativos','eventos','oficios','parcerias','relatorios'], id
                 ) NULLS LAST,
                 criado_em, id) AS pos
    FROM categorias
) r
WHERE r.id = c.id AND c.ordem = 0;
ALTER TABLE categorias DROP CONSTRAINT IF EXISTS ck_categorias_id_nao_vazio;
ALTER TABLE categorias DROP CONSTRAINT IF EXISTS ck_categorias_id_formato;
ALTER TABLE categorias ADD CONSTRAINT ck_categorias_id_formato CHECK (id ~ '^[a-z0-9][a-z0-9_-]*$');
CREATE INDEX IF NOT EXISTS ix_categorias_ordem ON categorias(ordem, nome);

-- documentos: classificação (geral | confidencial) -----------------------------
ALTER TABLE documentos ADD COLUMN IF NOT EXISTS classificacao VARCHAR(12) NOT NULL DEFAULT 'geral';
ALTER TABLE documentos DROP CONSTRAINT IF EXISTS ck_documentos_classificacao;
ALTER TABLE documentos ADD CONSTRAINT ck_documentos_classificacao CHECK (classificacao IN ('geral', 'confidencial'));
CREATE INDEX IF NOT EXISTS ix_documentos_data ON documentos(data_documento DESC);
CREATE INDEX IF NOT EXISTS ix_documentos_classificacao ON documentos(classificacao);

-- arquivos_documento: teto de 25 MB (falha se já houver arquivo maior) ----------
ALTER TABLE arquivos_documento DROP CONSTRAINT IF EXISTS ck_arquivos_tamanho;
ALTER TABLE arquivos_documento ADD CONSTRAINT ck_arquivos_tamanho CHECK (tamanho_bytes >= 0 AND tamanho_bytes <= 26214400);

-- tokens: redefinição x convite --------------------------------------------------
ALTER TABLE tokens_redefinicao_senha ADD COLUMN IF NOT EXISTS tipo VARCHAR(12) NOT NULL DEFAULT 'redefinicao';
ALTER TABLE tokens_redefinicao_senha DROP CONSTRAINT IF EXISTS ck_tokens_redefinicao_tipo;
ALTER TABLE tokens_redefinicao_senha ADD CONSTRAINT ck_tokens_redefinicao_tipo CHECK (tipo IN ('redefinicao', 'convite'));

-- auditoria: nomes preservados, código de ação padronizado, novos índices -------
ALTER TABLE auditoria ADD COLUMN IF NOT EXISTS entidade_nome VARCHAR(300);
ALTER TABLE auditoria ADD COLUMN IF NOT EXISTS usuario_nome VARCHAR(160);
UPDATE auditoria a SET usuario_nome = u.nome FROM usuarios u WHERE u.id = a.usuario_id AND a.usuario_nome IS NULL;
UPDATE auditoria a SET entidade_nome = d.titulo FROM documentos d
 WHERE a.entidade = 'documento' AND d.id::text = a.entidade_id AND a.entidade_nome IS NULL;
ALTER TABLE auditoria DROP CONSTRAINT IF EXISTS ck_auditoria_acao_nao_vazia;
ALTER TABLE auditoria DROP CONSTRAINT IF EXISTS ck_auditoria_acao_formato;
ALTER TABLE auditoria ADD CONSTRAINT ck_auditoria_acao_formato CHECK (acao ~ '^[a-z]+(\.[a-z]+)*$');
CREATE INDEX IF NOT EXISTS ix_auditoria_data ON auditoria(criado_em DESC);
CREATE INDEX IF NOT EXISTS ix_auditoria_entidade ON auditoria(entidade, entidade_id, criado_em DESC);

-- permissoes: nomes usados pelo frontend novo ---------------------------------------
-- 'documentos:consultar' passa a ser 'documentos:visualizar' (mantém os vínculos com os perfis).
UPDATE permissoes SET codigo = 'documentos:visualizar', descricao = 'Visualizar documentos'
WHERE codigo = 'documentos:consultar'
  AND NOT EXISTS (SELECT 1 FROM permissoes WHERE codigo = 'documentos:visualizar');
-- 'categorias:consultar' não é usada pelo frontend (ver docs/API-ADMIN.md).
DELETE FROM permissoes WHERE codigo = 'categorias:consultar';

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

-- Regra única de visibilidade: documento geral, ou confidencial com autorização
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
