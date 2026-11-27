-- Consultas de referência para o backend (V2). Execute no banco do projeto:
--   psql -U postgres -d <banco> -f database/queries.sql
-- As consultas de LEITURA rodam como estão, usando as variáveis \set abaixo (dados de seed-dev.sql).
-- As de ESCRITA estão comentadas como modelo. No backend, troque :variaveis por parâmetros
-- preparados do driver ($1, $2...). NUNCA concatene valores do usuário no SQL.
-- Em buscas com ILIKE, escape os caracteres % _ \ do termo digitado antes de montar o padrão.
SET search_path TO app_sindesei, public;

\set usuario_id 2
\set categoria ''
\set busca ''
\set tipo ''
\set de ''
\set ate ''
\set responsavel ''
\set classificacao ''
\set favoritos false
\set ordem recentes
\set limite 20
\set deslocamento 0
\set incluir_inativas false
-- listar_todos: SÓ true na tela Administração > Documentos (quem tem documentos:permissoes), para classificar
-- e gerenciar acesso. Regra do SINDESEI: o administrador gerencia o acesso, mas NÃO abre confidencial sem
-- autorização. Detalhe, download, busca comum, totais e IA continuam usando a visibilidade normal.
\set listar_todos false

-- =====================================================================
-- A. CATÁLOGO E DOCUMENTOS (usuário comum)
-- Toda leitura de documento aplica fn_usuario_pode_ver_documento (confidenciais).
-- Decisão do SINDESEI: nenhum perfil vê confidencial só por ser administrador; a função não olha perfil.
-- Quem criou o documento sempre o vê.
-- =====================================================================

-- A1. GET /categorias e GET /admin/categorias?incluirInativas=1
-- 'total' conta só documentos que ESTE usuário pode ver. Ordem definida pela administração.
SELECT c.id, c.nome, c.descricao, c.ativa, c.ordem,
       COUNT(d.id)::INTEGER AS total
FROM categorias c
LEFT JOIN documentos d ON d.categoria_id = c.id
                      AND fn_usuario_pode_ver_documento(:usuario_id, d.id)
WHERE c.ativa OR :incluir_inativas
GROUP BY c.id, c.nome, c.descricao, c.ativa, c.ordem
ORDER BY c.ordem, c.nome;

-- A2. GET /documentos com TODOS os filtros do contrato, ordenação e paginação.
-- Filtro vazio ('') = não filtra. 'total' (janela) é o total sem paginação.
-- Documento em categoria desativada continua listado (desativar não desvincula documentos).
-- Se a página pedida estiver além do fim, nenhuma linha volta: o backend responde itens=[] e consulta o total à parte.
SELECT d.id, d.titulo, d.categoria_id AS categoria, d.data_documento AS data,
       d.assunto, d.descricao, d.classificacao,
       u.nome AS criado_por,
       principal.extensao AS tipo, principal.tamanho_bytes AS "tamanhoBytes",
       EXISTS (SELECT 1 FROM favoritos f
               WHERE f.usuario_id = :usuario_id AND f.documento_id = d.id) AS favorito,
       CASE WHEN :listar_todos AND d.classificacao = 'confidencial' THEN jsonb_build_object(   -- resumo da coluna "Acesso"
            'usuarios', (SELECT COUNT(*) FROM documento_autorizacoes a WHERE a.documento_id = d.id AND a.usuario_id IS NOT NULL
                           AND (a.valida_ate IS NULL OR a.valida_ate >= CURRENT_DATE)),
            'grupos',   (SELECT COUNT(*) FROM documento_autorizacoes a WHERE a.documento_id = d.id AND a.grupo_id IS NOT NULL
                           AND (a.valida_ate IS NULL OR a.valida_ate >= CURRENT_DATE))) END AS autorizados,
       COUNT(*) OVER ()::INTEGER AS total
FROM documentos d
JOIN categorias c ON c.id = d.categoria_id
LEFT JOIN usuarios u ON u.id = d.criado_por
LEFT JOIN arquivos_documento principal ON principal.documento_id = d.id AND principal.principal
CROSS JOIN LATERAL (
    -- pontos de relevância (só usados com ordem=relevancia): título 3, assunto 2, palavra-chave 2, categoria 1
    SELECT CASE WHEN :'busca' = '' THEN 0 ELSE
             (CASE WHEN d.titulo  ILIKE '%' || :'busca' || '%' THEN 3 ELSE 0 END)
           + (CASE WHEN d.assunto ILIKE '%' || :'busca' || '%' THEN 2 ELSE 0 END)
           + (CASE WHEN EXISTS (SELECT 1 FROM documento_palavras_chave dpk
                                JOIN palavras_chave pk ON pk.id = dpk.palavra_chave_id
                                WHERE dpk.documento_id = d.id AND pk.termo ILIKE '%' || :'busca' || '%')
                   THEN 2 ELSE 0 END)
           + (CASE WHEN c.nome ILIKE '%' || :'busca' || '%' THEN 1 ELSE 0 END)
           END AS pontos
) rel
WHERE (:listar_todos OR fn_usuario_pode_ver_documento(:usuario_id, d.id))
  AND (:'categoria' = '' OR d.categoria_id = :'categoria')
  AND (:'tipo' = '' OR principal.extensao = lower(:'tipo'))
  AND (NULLIF(:'de', '')  IS NULL OR d.data_documento >= NULLIF(:'de', '')::date)
  AND (NULLIF(:'ate', '') IS NULL OR d.data_documento <= NULLIF(:'ate', '')::date)
  AND (:'responsavel' = '' OR u.nome ILIKE '%' || :'responsavel' || '%')
  AND (:'classificacao' = '' OR d.classificacao = :'classificacao')
  AND (NOT :favoritos OR EXISTS (SELECT 1 FROM favoritos f
                                 WHERE f.usuario_id = :usuario_id AND f.documento_id = d.id))
  AND (:'busca' = '' OR rel.pontos > 0)
ORDER BY
  CASE WHEN :'ordem' = 'relevancia' THEN rel.pontos END DESC,
  CASE WHEN :'ordem' = 'antigos'    THEN d.data_documento END ASC,
  CASE WHEN :'ordem' = 'nome_asc'   THEN lower(d.titulo) END ASC,
  CASE WHEN :'ordem' = 'nome_desc'  THEN lower(d.titulo) END DESC,
  d.data_documento DESC, d.id DESC          -- 'recentes' (padrão) e desempate
LIMIT :limite OFFSET :deslocamento;

-- A3. GET /documentos/:id — distingue 404 (não existe) de 403 (sem autorização).
-- Sem linha = 404. pode_ver = false = 403 (ou 404, se preferirem não revelar que existe).
SELECT d.id, d.titulo, d.categoria_id AS categoria, c.nome AS categoria_nome,
       d.data_documento AS data, d.assunto, d.descricao, d.classificacao,
       u.nome AS criado_por,
       fn_usuario_pode_ver_documento(:usuario_id, d.id) AS pode_ver,
       EXISTS (SELECT 1 FROM favoritos f
               WHERE f.usuario_id = :usuario_id AND f.documento_id = d.id) AS favorito
FROM documentos d
JOIN categorias c ON c.id = d.categoria_id
LEFT JOIN usuarios u ON u.id = d.criado_por
WHERE d.id = (SELECT MIN(id) FROM documentos);

-- A4. Palavras-chave do documento (array de textos no contrato).
SELECT pk.id, pk.termo
FROM documento_palavras_chave dpk
JOIN palavras_chave pk ON pk.id = dpk.palavra_chave_id
WHERE dpk.documento_id = (SELECT MIN(id) FROM documentos)
ORDER BY pk.termo;

-- A5. Arquivos do documento: arquivos[0] do contrato é o principal.
-- Só use depois de checar fn_usuario_pode_ver_documento. Nunca devolva storage_key ao front.
SELECT id, nome_original AS nome, extensao AS tipo, tamanho_bytes AS "tamanhoBytes",
       criado_em AS "criadoEm", principal, storage_key, mime_type, sha256
FROM arquivos_documento
WHERE documento_id = (SELECT MIN(id) FROM documentos)
ORDER BY principal DESC, criado_em, id;

-- A6. Painel inicial: contadores já respeitando a autorização do usuário.
SELECT (SELECT COUNT(*) FROM documentos d
         WHERE fn_usuario_pode_ver_documento(:usuario_id, d.id))::INTEGER AS documentos_cadastrados,
       (SELECT COUNT(*) FROM categorias WHERE ativa)::INTEGER AS categorias_ativas,
       (SELECT COUNT(DISTINCT d.categoria_id) FROM documentos d
         JOIN categorias c ON c.id = d.categoria_id AND c.ativa
         WHERE fn_usuario_pode_ver_documento(:usuario_id, d.id))::INTEGER AS categorias_com_documentos;

-- A7. Escrita de documento (modelo): tudo em UMA transação.
--   INSERT INTO documentos (titulo, categoria_id, data_documento, assunto, descricao, classificacao, criado_por)
--   VALUES (:titulo, :categoria, :data, :assunto, :descricao, COALESCE(:classificacao, 'geral'), :usuario_id)
--   RETURNING id;
--   -- classificacao só é aceita de quem tem documentos:permissoes; senão omita (padrão 'geral').
--   INSERT INTO palavras_chave (termo, termo_normalizado) VALUES (:termo, :termo_norm)
--   ON CONFLICT (termo_normalizado) DO UPDATE SET termo = palavras_chave.termo RETURNING id;
--   INSERT INTO documento_palavras_chave (documento_id, palavra_chave_id) VALUES (:doc_id, :pk_id) ON CONFLICT DO NOTHING;
--   INSERT INTO arquivos_documento (documento_id, nome_original, storage_key, extensao, mime_type, tamanho_bytes, sha256, principal, enviado_por)
--   VALUES (...);   -- principal = true só no arquivo principal; PATCH com novo arquivo: troque o principal na mesma transação.
-- Exclusão (DELETE /documentos/:id): remove arquivos (metadados), palavras-chave, autorizações, favoritos e fontes da IA.
--   Grave a auditoria ANTES (com entidade_nome) e apague os arquivos físicos do storage depois, com retentativas.
--   DELETE FROM documentos WHERE id = :documento_id;

-- =====================================================================
-- B. FAVORITOS
-- =====================================================================
-- B1. PUT /favoritos/:documentoId (idempotente). Antes, exija fn_usuario_pode_ver_documento = true (senão 403/404).
--   INSERT INTO favoritos (usuario_id, documento_id) VALUES (:usuario_id, :documento_id) ON CONFLICT DO NOTHING;
-- B2. DELETE /favoritos/:documentoId (idempotente).
--   DELETE FROM favoritos WHERE usuario_id = :usuario_id AND documento_id = :documento_id;
-- Quem perdeu o direito de ver o documento deixa de vê-lo em "Meus favoritos" (filtro de A2), sem apagar a linha.

-- =====================================================================
-- C. CONTA, LOGIN E SENHA
-- =====================================================================
-- C1. GET /me
SELECT u.id, u.nome, u.email,
       '***.' || substr(u.cpf, 4, 3) || '.***-**' AS cpf,   -- CPF só mascarado
       u.telefone, u.cargo, d.nome AS departamento,
       p.nome AS "nivelAcesso", u.foto_storage_key
FROM usuarios u
LEFT JOIN departamentos d ON d.id = u.departamento_id
JOIN perfis_acesso p ON p.id = u.perfil_id
WHERE u.id = :usuario_id AND u.ativo;

-- C2. Permissões efetivas (campo permissoes do GET /me).
SELECT pe.codigo
FROM usuarios u
JOIN perfil_permissoes pp ON pp.perfil_id = u.perfil_id
JOIN permissoes pe ON pe.id = pp.permissao_id
WHERE u.id = :usuario_id AND u.ativo
ORDER BY pe.codigo;

-- C3. Login: usuário bloqueado ou com convite pendente (sem senha) não entra.
-- A comparação da senha é no backend (Argon2id/bcrypt). Responda sempre com a mesma mensagem genérica.
SELECT id, senha_hash, perfil_id
FROM usuarios
WHERE lower(email) = lower('usuario@exemplo.invalid') AND ativo AND senha_hash IS NOT NULL;
--   Depois do login: UPDATE usuarios SET ultimo_login_em = CURRENT_TIMESTAMP WHERE id = :id;
--   e auditoria 'login'.

-- C4. Token de redefinição OU de convite: grave só o hash (SHA-256 em hex) do token aleatório.
--   INSERT INTO tokens_redefinicao_senha (usuario_id, token_hash, tipo, expira_em)
--   VALUES (:usuario_id, :sha256_hex, 'redefinicao', CURRENT_TIMESTAMP + INTERVAL '30 minutes');   -- convite: 'convite', prazo maior
-- C5. Validar token (não usado, não expirado). Consuma na MESMA transação que grava a nova senha:
--   SELECT id, usuario_id, tipo FROM tokens_redefinicao_senha
--    WHERE token_hash = :sha256_hex AND usado_em IS NULL AND expira_em > CURRENT_TIMESTAMP;
--   UPDATE tokens_redefinicao_senha SET usado_em = CURRENT_TIMESTAMP
--    WHERE id = :token_id AND usado_em IS NULL AND expira_em > CURRENT_TIMESTAMP;   -- 0 linhas = token já usado
--   UPDATE usuarios SET senha_hash = :novo_hash, atualizado_em = CURRENT_TIMESTAMP WHERE id = :usuario_id;

-- =====================================================================
-- D. ADMINISTRAÇÃO (exigem permissão no servidor; ver docs/API-ADMIN.md)
-- =====================================================================

-- D1. GET /admin/resumo
SELECT COUNT(*)::INTEGER AS total,
       COUNT(*) FILTER (WHERE ativo)::INTEGER AS ativos,
       COUNT(*) FILTER (WHERE NOT ativo)::INTEGER AS bloqueados
FROM usuarios;
SELECT a.id, a.criado_em AS quando, a.usuario_nome AS usuario, a.acao,
       a.entidade AS "recursoTipo", a.entidade_id AS "recursoId", a.entidade_nome AS "recursoNome"
FROM auditoria a ORDER BY a.criado_em DESC, a.id DESC LIMIT 5;

-- D2. GET /admin/usuarios (filtros: busca, perfil (id), departamento, situacao, paginação)
\set busca_usuario ''
\set perfil_id ''
\set departamento ''
\set situacao ''
SELECT u.id, u.nome, u.email,
       '***.' || substr(u.cpf, 4, 3) || '.***-**' AS cpf,
       u.telefone, u.cargo, d.nome AS departamento,
       u.perfil_id AS "perfilId", p.nome AS perfil,
       CASE WHEN u.ativo THEN 'ativo' ELSE 'bloqueado' END AS situacao,
       u.ultimo_login_em AS "ultimoAcesso", u.criado_em AS "criadoEm",
       COUNT(*) OVER ()::INTEGER AS total
FROM usuarios u
JOIN perfis_acesso p ON p.id = u.perfil_id
LEFT JOIN departamentos d ON d.id = u.departamento_id
WHERE (:'busca_usuario' = '' OR u.nome ILIKE '%' || :'busca_usuario' || '%' OR u.email ILIKE '%' || :'busca_usuario' || '%')
  AND (NULLIF(:'perfil_id', '') IS NULL OR u.perfil_id = NULLIF(:'perfil_id', '')::bigint)
  AND (:'departamento' = '' OR d.nome ILIKE '%' || :'departamento' || '%')
  AND (:'situacao' = '' OR u.ativo = (:'situacao' = 'ativo'))
ORDER BY u.nome, u.id
LIMIT :limite OFFSET :deslocamento;

-- D3. POST /admin/usuarios (modelo): cria SEM senha (convite) e gera token tipo 'convite'.
--   departamento chega como TEXTO; resolva/crie assim:
--   INSERT INTO departamentos (nome) VALUES (:departamento)
--   ON CONFLICT (nome) DO UPDATE SET nome = EXCLUDED.nome RETURNING id;
--   INSERT INTO usuarios (nome, email, cpf, telefone, cargo, departamento_id, perfil_id)   -- senha_hash fica NULL
--   VALUES (:nome, lower(btrim(:email)), :cpf_so_digitos, :telefone, :cargo, :departamento_id, :perfil_id) RETURNING id;
--   -- e-mail ou CPF repetidos geram unique_violation (23505): responda 409 com mensagem amigável.

-- D4. Bloquear/reativar: não pode bloquear o ÚLTIMO administrador de usuários.
-- Se esta consulta retornar 0 para o usuário-alvo, a operação é proibida.
SELECT COUNT(*)::INTEGER AS outros_gestores_ativos
FROM usuarios u
JOIN perfil_permissoes pp ON pp.perfil_id = u.perfil_id
JOIN permissoes pe ON pe.id = pp.permissao_id AND pe.codigo = 'usuarios:gerenciar'
WHERE u.ativo AND u.id <> :usuario_id;     -- :usuario_id aqui = usuário que seria bloqueado
--   UPDATE usuarios SET ativo = FALSE, atualizado_em = CURRENT_TIMESTAMP WHERE id = :alvo;   -- reativar: TRUE
--   O mesmo teste vale para trocar o perfil do último gestor e para retirar 'usuarios:gerenciar' do perfil.
--   Ao bloquear, encerre as sessões da pessoa no backend.

-- D5. GET /admin/perfis
SELECT p.id, p.nome, p.descricao,
       COALESCE(array_agg(pe.codigo ORDER BY pe.codigo) FILTER (WHERE pe.codigo IS NOT NULL), '{}') AS permissoes,
       (SELECT COUNT(*) FROM usuarios u WHERE u.perfil_id = p.id)::INTEGER AS usuarios
FROM perfis_acesso p
LEFT JOIN perfil_permissoes pp ON pp.perfil_id = p.id
LEFT JOIN permissoes pe ON pe.id = pp.permissao_id
WHERE p.ativo
GROUP BY p.id, p.nome, p.descricao
ORDER BY p.nome;

-- D6. PUT /admin/perfis/:id/permissoes (substitui o conjunto), em UMA transação:
--   DELETE FROM perfil_permissoes WHERE perfil_id = :perfil_id;
--   INSERT INTO perfil_permissoes (perfil_id, permissao_id)
--   SELECT :perfil_id, id FROM permissoes WHERE codigo = ANY(:codigos::text[]);
--   -- compare com o tamanho de :codigos: se algum código não existir, responda 400.

-- D7. Categorias (admin) — modelos de escrita:
--   Criar: o id é gerado pelo backend (slug do nome, minúsculo, sem acento, só [a-z0-9_-]; sufixo se já existir):
--     INSERT INTO categorias (id, nome, descricao, ordem)
--     VALUES (:slug, :nome, COALESCE(:descricao, ''), COALESCE((SELECT MAX(ordem) FROM categorias), 0) + 1);
--   Editar / desativar (NÃO apague nem desvincule documentos):
--     UPDATE categorias SET nome = :nome, descricao = :descricao, atualizado_em = CURRENT_TIMESTAMP WHERE id = :id;
--     UPDATE categorias SET ativa = :ativa, atualizado_em = CURRENT_TIMESTAMP WHERE id = :id;
--   Reordenar (PUT /admin/categorias/ordem com ids na ordem desejada), uma única instrução:
--     UPDATE categorias c SET ordem = x.pos
--     FROM unnest(:ids::text[]) WITH ORDINALITY AS x(id, pos) WHERE c.id = x.id;

-- D8. GET /admin/auditoria (filtros: usuario (nome), acao, documento (id ou nome), de, ate)
\set f_usuario ''
\set f_acao ''
\set f_documento ''
SELECT a.id, a.criado_em AS quando, COALESCE(a.usuario_nome, u.nome) AS usuario, a.acao,
       jsonb_build_object('tipo', a.entidade, 'id', a.entidade_id, 'nome', a.entidade_nome) AS recurso,
       a.detalhes, COUNT(*) OVER ()::INTEGER AS total
FROM auditoria a
LEFT JOIN usuarios u ON u.id = a.usuario_id
WHERE (:'f_usuario' = '' OR COALESCE(a.usuario_nome, u.nome) ILIKE '%' || :'f_usuario' || '%')
  AND (:'f_acao' = '' OR a.acao = :'f_acao')
  AND (:'f_documento' = '' OR (a.entidade = 'documento'
        AND (a.entidade_id = :'f_documento' OR a.entidade_nome ILIKE '%' || :'f_documento' || '%')))
  AND (NULLIF(:'de', '')  IS NULL OR a.criado_em >= NULLIF(:'de', '')::date)
  AND (NULLIF(:'ate', '') IS NULL OR a.criado_em <  NULLIF(:'ate', '')::date + 1)
ORDER BY a.criado_em DESC, a.id DESC
LIMIT :limite OFFSET :deslocamento;
-- Histórico por documento (inclusive após a exclusão dele): use  a.entidade = 'documento' AND a.entidade_id = :id::text
-- Registro de evento (só o servidor grava; a tabela é somente leitura para a interface):
--   INSERT INTO auditoria (usuario_id, usuario_nome, documento_id, acao, entidade, entidade_id, entidade_nome, detalhes, ip, user_agent)
--   VALUES (:usuario_id, :usuario_nome, :documento_id, 'documento.exclusao', 'documento', :documento_id::text, :titulo, '{}'::jsonb, :ip, :ua);

-- D9. GET /admin/configuracoes  e  PUT (limiteUploadMb 1..25; tiposArquivo em minúsculas, sem ponto)
SELECT limite_upload_mb AS "limiteUploadMb", tipos_arquivo AS "tiposArquivo" FROM configuracoes;
--   UPDATE configuracoes SET limite_upload_mb = :limite_mb, tipos_arquivo = :tipos::text[],
--          atualizado_em = CURRENT_TIMESTAMP, atualizado_por = :usuario_id;

-- =====================================================================
-- E. ACESSO A DOCUMENTOS CONFIDENCIAIS (exige documentos:permissoes)
-- =====================================================================
-- E1. GET /admin/documentos/:id/acesso
SELECT d.classificacao,
       a.id, CASE WHEN a.usuario_id IS NOT NULL THEN 'usuario' ELSE 'grupo' END AS tipo,
       COALESCE(a.usuario_id, a.grupo_id) AS "sujeitoId",
       COALESCE(u.nome, g.nome) AS nome,
       cp.nome AS "concedidoPor", a.concedido_em AS "concedidoEm", a.valida_ate AS "validaAte",
       (a.valida_ate IS NOT NULL AND a.valida_ate < CURRENT_DATE) AS expirada
FROM documentos d
LEFT JOIN documento_autorizacoes a ON a.documento_id = d.id
LEFT JOIN usuarios u ON u.id = a.usuario_id
LEFT JOIN grupos g ON g.id = a.grupo_id
LEFT JOIN usuarios cp ON cp.id = a.concedido_por
WHERE d.id = (SELECT id FROM documentos WHERE classificacao = 'confidencial' ORDER BY id LIMIT 1)
ORDER BY a.concedido_em, a.id;

-- E2. Escritas (modelos), cada uma com auditoria no mesmo passo:
--   Classificar:  UPDATE documentos SET classificacao = :classificacao, atualizado_em = CURRENT_TIMESTAMP WHERE id = :id;
--     (ao voltar para 'geral', as autorizações NÃO são apagadas: ficam sem efeito e valem de novo se virar confidencial)
--   Conceder:     INSERT INTO documento_autorizacoes (documento_id, usuario_id, grupo_id, valida_ate, concedido_por)
--                 VALUES (:id, :usuario_id_ou_null, :grupo_id_ou_null, :valida_ate, :admin_id);   -- 23505 => 409
--   Alterar prazo: UPDATE documento_autorizacoes SET valida_ate = :valida_ate WHERE id = :aut_id AND documento_id = :id;
--   Revogar:      DELETE FROM documento_autorizacoes WHERE id = :aut_id AND documento_id = :id;

-- E3. GET /admin/grupos?busca=&limite=
\set busca_grupo ''
SELECT g.id, g.nome, g.descricao,
       (SELECT COUNT(*) FROM grupo_membros gm WHERE gm.grupo_id = g.id)::INTEGER AS membros,
       COUNT(*) OVER ()::INTEGER AS total
FROM grupos g
WHERE g.ativo AND (:'busca_grupo' = '' OR g.nome ILIKE '%' || :'busca_grupo' || '%')
ORDER BY g.nome
LIMIT :limite OFFSET :deslocamento;

-- E4. Versão enxuta do resumo "autorizados" (a consulta A2 com listar_todos = true já devolve a coluna junto
-- com todos os filtros da tela). Não aplica fn_usuario_pode_ver_documento: só metadados, nunca o arquivo.
SELECT d.id, d.titulo, d.classificacao,
       CASE WHEN d.classificacao = 'confidencial' THEN jsonb_build_object(
            'usuarios', COUNT(a.id) FILTER (WHERE a.usuario_id IS NOT NULL
                                              AND (a.valida_ate IS NULL OR a.valida_ate >= CURRENT_DATE)),
            'grupos',   COUNT(a.id) FILTER (WHERE a.grupo_id IS NOT NULL
                                              AND (a.valida_ate IS NULL OR a.valida_ate >= CURRENT_DATE))) END AS autorizados
FROM documentos d
LEFT JOIN documento_autorizacoes a ON a.documento_id = d.id
GROUP BY d.id, d.titulo, d.classificacao
ORDER BY d.data_documento DESC, d.id DESC
LIMIT :limite OFFSET :deslocamento;

-- =====================================================================
-- F. ASSISTENTE IA (histórico). O serviço de IA em si é responsabilidade do backend.
-- =====================================================================
-- F1. GET /assistente/conversas
SELECT id, titulo, atualizada_em AS "atualizadaEm"
FROM assistente_conversas WHERE usuario_id = :usuario_id ORDER BY atualizada_em DESC, id DESC;

-- F2. GET /assistente/conversas/:id — confira que a conversa é DO usuário autenticado.
-- As fontes só aparecem se o usuário AINDA pode ver o documento.
SELECT m.id, m.papel, m.texto, m.criada_em AS "criadaEm",
       COALESCE(jsonb_agg(jsonb_build_object('documentoId', d.id, 'titulo', d.titulo, 'trecho', f.trecho))
                FILTER (WHERE d.id IS NOT NULL), '[]'::jsonb) AS fontes
FROM assistente_mensagens m
JOIN assistente_conversas c ON c.id = m.conversa_id AND c.usuario_id = :usuario_id
LEFT JOIN assistente_mensagem_fontes f ON f.mensagem_id = m.id
LEFT JOIN documentos d ON d.id = f.documento_id AND fn_usuario_pode_ver_documento(:usuario_id, d.id)
WHERE m.conversa_id = (SELECT MIN(id) FROM assistente_conversas)
GROUP BY m.id
ORDER BY m.criada_em, m.id;
-- F3. Nova mensagem (modelo): crie a conversa se conversaId for nulo, grave a pergunta e a resposta,
--     e atualize assistente_conversas.atualizada_em. A busca de documentos da IA deve usar a mesma
--     regra de visibilidade (fn_usuario_pode_ver_documento) do usuário que perguntou.
