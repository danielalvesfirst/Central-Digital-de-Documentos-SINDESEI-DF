-- SINDESEI-DF | Migração 002: quem criou o documento sempre o vê, mesmo confidencial.
-- Para bancos já na V2. Pode ser rodada mais de uma vez.
BEGIN;
SET search_path TO app_sindesei, public;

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
