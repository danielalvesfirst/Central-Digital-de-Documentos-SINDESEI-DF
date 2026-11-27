-- Testes do banco SINDESEI-DF (V2). Autocontido: cria os próprios dados e termina com ROLLBACK,
-- então NÃO altera o banco. Pode rodar com ou sem seed.
--   psql -U postgres -d <banco> -v ON_ERROR_STOP=1 -f database/tests.sql
-- Qualquer teste que falhar interrompe a execução com a mensagem "FALHOU ...".
-- Se terminar em "TODOS OS TESTES PASSARAM", está tudo certo.
\set ON_ERROR_STOP on
\set QUIET on
SET client_min_messages TO notice;
BEGIN;
SET search_path TO app_sindesei, public;

-- Auxiliares (existem só nesta sessão) ------------------------------------------------
CREATE FUNCTION pg_temp.afirmar(p_cond BOOLEAN, p_nome TEXT) RETURNS VOID LANGUAGE plpgsql AS $$
BEGIN
    IF p_cond IS DISTINCT FROM TRUE THEN RAISE EXCEPTION 'FALHOU - %', p_nome; END IF;
    RAISE NOTICE 'OK  - %', p_nome;
END $$;

-- Executa um comando que DEVE falhar com o SQLSTATE esperado (23505 unique, 23503 FK, 23502 not null, 23514 check).
CREATE FUNCTION pg_temp.deve_falhar(p_sql TEXT, p_estado TEXT, p_nome TEXT) RETURNS VOID LANGUAGE plpgsql AS $$
DECLARE v_falhou BOOLEAN := TRUE; v_estado TEXT; v_msg TEXT;
BEGIN
    BEGIN
        EXECUTE p_sql;
        v_falhou := FALSE;
    EXCEPTION WHEN OTHERS THEN
        v_estado := SQLSTATE; v_msg := SQLERRM;
    END;
    IF NOT v_falhou AND v_estado IS NULL THEN RAISE EXCEPTION 'FALHOU (era para dar erro e não deu) - %', p_nome; END IF;
    IF v_estado IS DISTINCT FROM p_estado THEN
        RAISE EXCEPTION 'FALHOU (esperado %, veio % : %) - %', p_estado, v_estado, v_msg, p_nome;
    END IF;
    RAISE NOTICE 'OK  - % [%]', p_nome, p_estado;
END $$;

-- 1. ESTRUTURA ---------------------------------------------------------------------------
SELECT pg_temp.afirmar((SELECT COUNT(*) FROM information_schema.tables
                         WHERE table_schema = 'app_sindesei' AND table_type = 'BASE TABLE') = 21,
                       '1.1 existem 21 tabelas no schema app_sindesei');
SELECT pg_temp.afirmar(to_regprocedure('app_sindesei.fn_usuario_pode_ver_documento(bigint,bigint)') IS NOT NULL,
                       '1.2 função de visibilidade existe');
SELECT pg_temp.afirmar((SELECT COUNT(*) FROM configuracoes) = 1, '1.3 configuracoes tem exatamente 1 linha');

-- Dados-base dos testes -------------------------------------------------------------------
INSERT INTO perfis_acesso (codigo, nome) VALUES ('t_perfil', 'Perfil de Teste');
INSERT INTO permissoes (codigo, descricao) VALUES ('t:perm', 'Permissão de teste');
INSERT INTO perfil_permissoes (perfil_id, permissao_id)
SELECT p.id, pe.id FROM perfis_acesso p, permissoes pe WHERE p.codigo = 't_perfil' AND pe.codigo = 't:perm';
INSERT INTO categorias (id, nome, ordem) VALUES ('tcat', 'Categoria de Teste', 90), ('tcat2', 'Categoria de Teste 2', 91);
INSERT INTO usuarios (nome, email, perfil_id, cpf)
SELECT v.n, v.e, (SELECT id FROM perfis_acesso WHERE codigo = 't_perfil'), v.c
FROM (VALUES ('Teste A', 'teste_a@teste.invalid', '11111111111'),
             ('Teste B', 'teste_b@teste.invalid', NULL),
             ('Teste C', 'teste_c@teste.invalid', NULL),
             ('Teste Autor', 'teste_autor@teste.invalid', NULL)) AS v(n, e, c);
INSERT INTO grupos (nome) VALUES ('Grupo de Teste');
INSERT INTO grupo_membros (grupo_id, usuario_id)
SELECT g.id, u.id FROM grupos g, usuarios u WHERE g.nome = 'Grupo de Teste' AND u.email = 'teste_a@teste.invalid';
INSERT INTO documentos (titulo, categoria_id, data_documento, assunto, classificacao, criado_por)
SELECT 'DOC GERAL TESTE', 'tcat', DATE '2026-01-10', 'assunto', 'geral', id FROM usuarios WHERE email = 'teste_autor@teste.invalid';
INSERT INTO documentos (titulo, categoria_id, data_documento, assunto, classificacao, criado_por)
SELECT 'DOC CONFIDENCIAL TESTE', 'tcat', DATE '2026-01-11', 'assunto', 'confidencial', id FROM usuarios WHERE email = 'teste_autor@teste.invalid';

-- 2. USUÁRIOS -----------------------------------------------------------------------------
SELECT pg_temp.afirmar((SELECT senha_hash IS NULL FROM usuarios WHERE email = 'teste_a@teste.invalid'),
                       '2.1 usuário convidado pode existir sem senha (senha_hash NULL)');
SELECT pg_temp.deve_falhar($$INSERT INTO usuarios (nome, email, perfil_id)
    SELECT 'Dup', 'TESTE_A@teste.invalid', id FROM perfis_acesso WHERE codigo = 't_perfil'$$,
    '23505', '2.2 e-mail duplicado (sem distinguir maiúsculas) é rejeitado');
SELECT pg_temp.deve_falhar($$INSERT INTO usuarios (nome, email, perfil_id, cpf)
    SELECT 'Dup', 'outro@teste.invalid', id, '11111111111' FROM perfis_acesso WHERE codigo = 't_perfil'$$,
    '23505', '2.3 CPF duplicado é rejeitado');
SELECT pg_temp.deve_falhar($$INSERT INTO usuarios (nome, email, perfil_id, cpf)
    SELECT 'X', 'x@teste.invalid', id, '123' FROM perfis_acesso WHERE codigo = 't_perfil'$$,
    '23514', '2.4 CPF com formato inválido é rejeitado');
SELECT pg_temp.deve_falhar($$INSERT INTO usuarios (nome, email, perfil_id) VALUES ('Sem perfil', 'sp@teste.invalid', NULL)$$,
    '23502', '2.5 usuário exige perfil');
SELECT pg_temp.deve_falhar($$INSERT INTO usuarios (nome, email, perfil_id) VALUES ('Perfil fantasma', 'pf@teste.invalid', -1)$$,
    '23503', '2.6 perfil inexistente é rejeitado (FK)');
SELECT pg_temp.deve_falhar($$DELETE FROM perfis_acesso WHERE codigo = 't_perfil'$$,
    '23503', '2.7 perfil em uso não pode ser apagado (RESTRICT)');

-- 3. CATEGORIAS ----------------------------------------------------------------------------
SELECT pg_temp.deve_falhar($$INSERT INTO categorias (id, nome) VALUES ('Nova Cat', 'Id inválido')$$,
    '23514', '3.1 id de categoria com espaço/maiúscula é rejeitado');
SELECT pg_temp.deve_falhar($$INSERT INTO categorias (id, nome) VALUES ('outra', 'Categoria de Teste')$$,
    '23505', '3.2 nome de categoria duplicado é rejeitado');
SELECT pg_temp.deve_falhar($$DELETE FROM categorias WHERE id = 'tcat'$$,
    '23503', '3.3 categoria com documentos não pode ser apagada (RESTRICT)');
UPDATE categorias c SET ordem = x.pos
FROM unnest(ARRAY['tcat2', 'tcat']) WITH ORDINALITY AS x(id, pos) WHERE c.id = x.id;
SELECT pg_temp.afirmar((SELECT ordem FROM categorias WHERE id = 'tcat2') = 1
                   AND (SELECT ordem FROM categorias WHERE id = 'tcat') = 2,
                       '3.4 reordenação de categorias com uma única instrução (unnest WITH ORDINALITY)');
UPDATE categorias SET ativa = FALSE WHERE id = 'tcat';
SELECT pg_temp.afirmar((SELECT COUNT(*) FROM documentos WHERE categoria_id = 'tcat') = 2,
                       '3.5 desativar categoria não desvincula documentos');

-- 4. DOCUMENTOS E ARQUIVOS -----------------------------------------------------------------
SELECT pg_temp.deve_falhar($$INSERT INTO documentos (titulo, categoria_id, data_documento, assunto, classificacao)
    VALUES ('x', 'tcat', CURRENT_DATE, 'x', 'secreto')$$, '23514', '4.1 classificação inválida é rejeitada');
SELECT pg_temp.deve_falhar($$INSERT INTO documentos (titulo, categoria_id, data_documento, assunto)
    VALUES ('x', 'nao_existe', CURRENT_DATE, 'x')$$, '23503', '4.2 categoria inexistente é rejeitada (FK)');
SELECT pg_temp.deve_falhar($$INSERT INTO documentos (titulo, categoria_id, data_documento, assunto)
    VALUES ('   ', 'tcat', CURRENT_DATE, 'x')$$, '23514', '4.3 título em branco é rejeitado');
SELECT pg_temp.afirmar((SELECT classificacao FROM documentos WHERE titulo = 'DOC GERAL TESTE') = 'geral'
                   AND (SELECT COUNT(*) FROM arquivos_documento a JOIN documentos d ON d.id = a.documento_id
                         WHERE d.titulo = 'DOC GERAL TESTE') = 0,
                       '4.4 documento sem arquivo é permitido');
INSERT INTO arquivos_documento (documento_id, nome_original, storage_key, extensao, tamanho_bytes, principal)
SELECT id, 'a.pdf', 'chave-teste-1', 'pdf', 1000, TRUE FROM documentos WHERE titulo = 'DOC GERAL TESTE';
SELECT pg_temp.deve_falhar($$INSERT INTO arquivos_documento (documento_id, nome_original, storage_key, extensao, tamanho_bytes, principal)
    SELECT id, 'b.pdf', 'chave-teste-2', 'pdf', 1, TRUE FROM documentos WHERE titulo = 'DOC GERAL TESTE'$$,
    '23505', '4.5 dois arquivos principais no mesmo documento são rejeitados');
INSERT INTO arquivos_documento (documento_id, nome_original, storage_key, extensao, tamanho_bytes, principal)
SELECT id, 'anexo.zip', 'chave-teste-3', 'zip', 26214400, FALSE FROM documentos WHERE titulo = 'DOC GERAL TESTE';
SELECT pg_temp.afirmar(TRUE, '4.6 anexo (não principal) de exatamente 25 MB é aceito');
SELECT pg_temp.deve_falhar($$INSERT INTO arquivos_documento (documento_id, nome_original, storage_key, extensao, tamanho_bytes)
    SELECT id, 'g.pdf', 'chave-teste-4', 'pdf', 26214401 FROM documentos WHERE titulo = 'DOC GERAL TESTE'$$,
    '23514', '4.7 arquivo acima de 25 MB é rejeitado');
SELECT pg_temp.deve_falhar($$INSERT INTO arquivos_documento (documento_id, nome_original, storage_key, extensao, tamanho_bytes)
    SELECT id, 'g.PDF', 'chave-teste-5', 'PDF', 10 FROM documentos WHERE titulo = 'DOC GERAL TESTE'$$,
    '23514', '4.8 extensão deve estar em minúsculas');
SELECT pg_temp.deve_falhar($$INSERT INTO arquivos_documento (documento_id, nome_original, storage_key, extensao, tamanho_bytes)
    SELECT id, 'g.pdf', 'chave-teste-1', 'pdf', 10 FROM documentos WHERE titulo = 'DOC GERAL TESTE'$$,
    '23505', '4.9 storage_key repetida é rejeitada');

-- 5. VISIBILIDADE DE CONFIDENCIAIS --------------------------------------------------------
-- A = membro do grupo; B = autorização direta; C = ninguém.
CREATE FUNCTION pg_temp.ve(p_email TEXT, p_titulo TEXT) RETURNS BOOLEAN LANGUAGE sql AS $$
    SELECT fn_usuario_pode_ver_documento((SELECT id FROM usuarios WHERE email = p_email),
                                         (SELECT id FROM documentos WHERE titulo = p_titulo));
$$;
SELECT pg_temp.afirmar(pg_temp.ve('teste_c@teste.invalid', 'DOC GERAL TESTE'), '5.1 documento geral: qualquer usuário vê');
SELECT pg_temp.afirmar(NOT pg_temp.ve('teste_c@teste.invalid', 'DOC CONFIDENCIAL TESTE'), '5.2 confidencial sem autorização: não vê');
INSERT INTO documento_autorizacoes (documento_id, grupo_id)
SELECT d.id, g.id FROM documentos d, grupos g WHERE d.titulo = 'DOC CONFIDENCIAL TESTE' AND g.nome = 'Grupo de Teste';
INSERT INTO documento_autorizacoes (documento_id, usuario_id, valida_ate)
SELECT d.id, u.id, CURRENT_DATE FROM documentos d, usuarios u
WHERE d.titulo = 'DOC CONFIDENCIAL TESTE' AND u.email = 'teste_b@teste.invalid';
SELECT pg_temp.afirmar(pg_temp.ve('teste_a@teste.invalid', 'DOC CONFIDENCIAL TESTE'), '5.3 autorizado por GRUPO (é membro): vê');
SELECT pg_temp.afirmar(pg_temp.ve('teste_b@teste.invalid', 'DOC CONFIDENCIAL TESTE'), '5.4 autorizado direto com prazo até hoje: vê (prazo inclusivo)');
SELECT pg_temp.afirmar(NOT pg_temp.ve('teste_c@teste.invalid', 'DOC CONFIDENCIAL TESTE'), '5.5 quem não é membro nem autorizado continua sem ver');
UPDATE documento_autorizacoes SET valida_ate = CURRENT_DATE - 1
WHERE usuario_id IS NOT NULL AND documento_id = (SELECT id FROM documentos WHERE titulo = 'DOC CONFIDENCIAL TESTE');
SELECT pg_temp.afirmar(NOT pg_temp.ve('teste_b@teste.invalid', 'DOC CONFIDENCIAL TESTE'), '5.6 autorização com prazo vencido deixa de valer');
UPDATE grupos SET ativo = FALSE WHERE nome = 'Grupo de Teste';
SELECT pg_temp.afirmar(NOT pg_temp.ve('teste_a@teste.invalid', 'DOC CONFIDENCIAL TESTE'), '5.7 grupo desativado não concede acesso');
UPDATE grupos SET ativo = TRUE WHERE nome = 'Grupo de Teste';
DELETE FROM grupo_membros WHERE usuario_id = (SELECT id FROM usuarios WHERE email = 'teste_a@teste.invalid');
SELECT pg_temp.afirmar(NOT pg_temp.ve('teste_a@teste.invalid', 'DOC CONFIDENCIAL TESTE'), '5.8 sair do grupo revoga o acesso por grupo');
INSERT INTO grupo_membros (grupo_id, usuario_id)
SELECT g.id, u.id FROM grupos g, usuarios u WHERE g.nome = 'Grupo de Teste' AND u.email = 'teste_a@teste.invalid';
UPDATE documentos SET classificacao = 'geral' WHERE titulo = 'DOC CONFIDENCIAL TESTE';
SELECT pg_temp.afirmar(pg_temp.ve('teste_c@teste.invalid', 'DOC CONFIDENCIAL TESTE'), '5.9 reclassificar para geral libera para todos');
SELECT pg_temp.afirmar((SELECT COUNT(*) FROM documento_autorizacoes a JOIN documentos d ON d.id = a.documento_id
                         WHERE d.titulo = 'DOC CONFIDENCIAL TESTE') = 2,
                       '5.10 reclassificar NÃO apaga as autorizações');
UPDATE documentos SET classificacao = 'confidencial' WHERE titulo = 'DOC CONFIDENCIAL TESTE';
SELECT pg_temp.afirmar(NOT pg_temp.ve('teste_c@teste.invalid', 'DOC CONFIDENCIAL TESTE'), '5.11 voltando a confidencial, volta a restringir');
SELECT pg_temp.afirmar(NOT pg_temp.ve('teste_a@teste.invalid', 'DOC INEXISTENTE'), '5.12 documento inexistente: função retorna falso');

-- Decisão do SINDESEI: administrador (documentos:permissoes) gerencia o acesso, mas não abre confidencial sem autorização.
INSERT INTO permissoes (codigo, descricao) VALUES ('documentos:permissoes', 'Gerenciar acesso aos documentos') ON CONFLICT (codigo) DO NOTHING;
INSERT INTO perfis_acesso (codigo, nome) VALUES ('t_admin', 'Admin de Teste');
INSERT INTO perfil_permissoes (perfil_id, permissao_id)
SELECT p.id, pe.id FROM perfis_acesso p, permissoes pe WHERE p.codigo = 't_admin' AND pe.codigo = 'documentos:permissoes';
INSERT INTO usuarios (nome, email, perfil_id)
SELECT 'Admin Teste', 'teste_admin@teste.invalid', id FROM perfis_acesso WHERE codigo = 't_admin';
SELECT pg_temp.afirmar(NOT pg_temp.ve('teste_admin@teste.invalid', 'DOC CONFIDENCIAL TESTE'),
                       '5.13 administrador (documentos:permissoes) sem autorização NÃO vê o confidencial');

SELECT pg_temp.afirmar(pg_temp.ve('teste_autor@teste.invalid', 'DOC CONFIDENCIAL TESTE'),
                       '5.14 quem criou o documento confidencial sempre o vê');

-- 6. AUTORIZAÇÕES: REGRAS DE INTEGRIDADE ------------------------------------------------------
SELECT pg_temp.deve_falhar($$INSERT INTO documento_autorizacoes (documento_id)
    SELECT id FROM documentos WHERE titulo = 'DOC CONFIDENCIAL TESTE'$$, '23514', '6.1 autorização sem destinatário é rejeitada');
SELECT pg_temp.deve_falhar($$INSERT INTO documento_autorizacoes (documento_id, usuario_id, grupo_id)
    SELECT d.id, u.id, g.id FROM documentos d, usuarios u, grupos g
    WHERE d.titulo = 'DOC CONFIDENCIAL TESTE' AND u.email = 'teste_c@teste.invalid' AND g.nome = 'Grupo de Teste'$$,
    '23514', '6.2 autorização para usuário E grupo ao mesmo tempo é rejeitada');
SELECT pg_temp.deve_falhar($$INSERT INTO documento_autorizacoes (documento_id, grupo_id)
    SELECT d.id, g.id FROM documentos d, grupos g WHERE d.titulo = 'DOC CONFIDENCIAL TESTE' AND g.nome = 'Grupo de Teste'$$,
    '23505', '6.3 autorização duplicada para o mesmo grupo é rejeitada (API responde 409)');
SELECT pg_temp.deve_falhar($$INSERT INTO documento_autorizacoes (documento_id, usuario_id)
    SELECT d.id, u.id FROM documentos d, usuarios u WHERE d.titulo = 'DOC CONFIDENCIAL TESTE' AND u.email = 'teste_b@teste.invalid'$$,
    '23505', '6.4 autorização duplicada para o mesmo usuário é rejeitada (API responde 409)');

-- 7. FAVORITOS, IA, AUDITORIA E EXCLUSÃO FÍSICA DO DOCUMENTO ---------------------------------
INSERT INTO favoritos (usuario_id, documento_id)
SELECT u.id, d.id FROM usuarios u, documentos d WHERE u.email = 'teste_a@teste.invalid' AND d.titulo = 'DOC CONFIDENCIAL TESTE';
SELECT pg_temp.deve_falhar($$INSERT INTO favoritos (usuario_id, documento_id)
    SELECT u.id, d.id FROM usuarios u, documentos d WHERE u.email = 'teste_a@teste.invalid' AND d.titulo = 'DOC CONFIDENCIAL TESTE'$$,
    '23505', '7.1 favorito duplicado é rejeitado');
INSERT INTO palavras_chave (termo, termo_normalizado) VALUES ('Térmo Teste', 'termo teste');
INSERT INTO documento_palavras_chave (documento_id, palavra_chave_id)
SELECT d.id, p.id FROM documentos d, palavras_chave p WHERE d.titulo = 'DOC CONFIDENCIAL TESTE' AND p.termo_normalizado = 'termo teste';
SELECT pg_temp.deve_falhar($$INSERT INTO palavras_chave (termo, termo_normalizado) VALUES ('termo teste', 'termo teste')$$,
    '23505', '7.2 palavra-chave normalizada repetida é rejeitada');
INSERT INTO assistente_conversas (usuario_id, titulo) SELECT id, 'Conversa de teste' FROM usuarios WHERE email = 'teste_a@teste.invalid';
INSERT INTO assistente_mensagens (conversa_id, papel, texto) SELECT id, 'usuario', 'Pergunta?' FROM assistente_conversas WHERE titulo = 'Conversa de teste';
INSERT INTO assistente_mensagens (conversa_id, papel, texto) SELECT id, 'assistente', repeat('r', 5000) FROM assistente_conversas WHERE titulo = 'Conversa de teste';
INSERT INTO assistente_mensagem_fontes (mensagem_id, documento_id, trecho)
SELECT m.id, d.id, 'trecho' FROM assistente_mensagens m JOIN assistente_conversas c ON c.id = m.conversa_id AND c.titulo = 'Conversa de teste',
     documentos d WHERE m.papel = 'assistente' AND d.titulo = 'DOC CONFIDENCIAL TESTE';
SELECT pg_temp.afirmar(TRUE, '7.3 resposta da IA com mais de 2000 caracteres é aceita');
SELECT pg_temp.deve_falhar($$INSERT INTO assistente_mensagens (conversa_id, papel, texto)
    SELECT id, 'usuario', repeat('p', 2001) FROM assistente_conversas WHERE titulo = 'Conversa de teste'$$, '23514', '7.4 pergunta do usuário acima de 2000 caracteres é rejeitada');
SELECT pg_temp.deve_falhar($$INSERT INTO assistente_mensagens (conversa_id, papel, texto)
    SELECT id, 'robo', 'x' FROM assistente_conversas WHERE titulo = 'Conversa de teste'$$, '23514', '7.5 papel de mensagem inválido é rejeitado');
-- fonte só aparece se o usuário ainda pode ver o documento (consulta F2 do queries.sql)
SELECT pg_temp.afirmar(
    (SELECT COUNT(*) FROM assistente_mensagem_fontes f JOIN documentos d ON d.id = f.documento_id
      WHERE d.titulo = 'DOC CONFIDENCIAL TESTE'
        AND fn_usuario_pode_ver_documento((SELECT id FROM usuarios WHERE email = 'teste_c@teste.invalid'), d.id)) = 0
    AND
    (SELECT COUNT(*) FROM assistente_mensagem_fontes f JOIN documentos d ON d.id = f.documento_id
      WHERE d.titulo = 'DOC CONFIDENCIAL TESTE'
        AND fn_usuario_pode_ver_documento((SELECT id FROM usuarios WHERE email = 'teste_a@teste.invalid'), d.id)) = 1,
    '7.6 fonte da IA é filtrada pela visibilidade do usuário');

SELECT pg_temp.deve_falhar($$INSERT INTO auditoria (acao, entidade) VALUES ('Login Inválido!', 'usuario')$$,
    '23514', '7.7 código de ação fora do padrão é rejeitado');
INSERT INTO auditoria (usuario_id, usuario_nome, documento_id, acao, entidade, entidade_id, entidade_nome)
SELECT u.id, u.nome, d.id, 'documento.exclusao', 'documento', d.id::text, d.titulo
FROM usuarios u, documentos d WHERE u.email = 'teste_a@teste.invalid' AND d.titulo = 'DOC CONFIDENCIAL TESTE';

-- guarda o id para conferir depois da exclusão
SELECT id AS id_doc_excluido FROM documentos WHERE titulo = 'DOC CONFIDENCIAL TESTE' \gset
DELETE FROM documentos WHERE id = :id_doc_excluido;
SELECT pg_temp.afirmar(
    (SELECT COUNT(*) FROM documento_autorizacoes WHERE documento_id = :id_doc_excluido) = 0
    AND (SELECT COUNT(*) FROM favoritos WHERE documento_id = :id_doc_excluido) = 0
    AND (SELECT COUNT(*) FROM documento_palavras_chave WHERE documento_id = :id_doc_excluido) = 0
    AND (SELECT COUNT(*) FROM assistente_mensagem_fontes WHERE documento_id = :id_doc_excluido) = 0,
    '7.8 excluir documento remove autorizações, favoritos, palavras-chave e fontes da IA');
SELECT pg_temp.afirmar(
    (SELECT COUNT(*) FROM auditoria WHERE entidade = 'documento' AND entidade_id = :id_doc_excluido::text
        AND documento_id IS NULL AND entidade_nome = 'DOC CONFIDENCIAL TESTE') = 1,
    '7.9 auditoria sobrevive à exclusão (documento_id vira NULL; id e nome ficam registrados)');
SELECT pg_temp.afirmar((SELECT COUNT(*) FROM assistente_mensagens m JOIN assistente_conversas c ON c.id = m.conversa_id
                         WHERE c.titulo = 'Conversa de teste') = 2,
                       '7.10 mensagens da IA permanecem após excluir o documento citado');
-- exclusão do arquivo: metadados saem do banco junto com o documento
SELECT id AS id_doc_geral FROM documentos WHERE titulo = 'DOC GERAL TESTE' \gset
DELETE FROM documentos WHERE id = :id_doc_geral;
SELECT pg_temp.afirmar((SELECT COUNT(*) FROM arquivos_documento WHERE documento_id = :id_doc_geral) = 0,
                       '7.11 excluir documento remove os metadados dos arquivos (o arquivo físico é com o backend)');

-- 8. USUÁRIOS: EXCLUSÃO E BLOQUEIO -------------------------------------------------------------
SELECT pg_temp.afirmar((SELECT COUNT(*) FROM assistente_conversas WHERE titulo = 'Conversa de teste') = 1, '8.1 conversa existe antes de remover o usuário');
SELECT id AS id_usuario_a FROM usuarios WHERE email = 'teste_a@teste.invalid' \gset
DELETE FROM usuarios WHERE id = :id_usuario_a;
SELECT pg_temp.afirmar((SELECT COUNT(*) FROM assistente_conversas WHERE titulo = 'Conversa de teste') = 0
                   AND (SELECT COUNT(*) FROM assistente_mensagens WHERE texto = 'Pergunta?') = 0
                   AND (SELECT COUNT(*) FROM grupo_membros WHERE usuario_id = :id_usuario_a) = 0,
                       '8.2 remover usuário apaga conversas, mensagens e participação em grupos');
SELECT pg_temp.afirmar((SELECT COUNT(*) FROM auditoria WHERE usuario_id IS NULL AND usuario_nome = 'Teste A') = 1,
                       '8.3 auditoria preserva o NOME de quem agiu mesmo após remover o usuário');
-- bloqueio: usuário bloqueado não passa na consulta de login
UPDATE usuarios SET senha_hash = 'hash-de-teste' WHERE email = 'teste_b@teste.invalid';
SELECT pg_temp.afirmar((SELECT COUNT(*) FROM usuarios WHERE lower(email) = 'teste_b@teste.invalid' AND ativo AND senha_hash IS NOT NULL) = 1,
                       '8.4 usuário ativo com senha passa na consulta de login');
UPDATE usuarios SET ativo = FALSE WHERE email = 'teste_b@teste.invalid';
SELECT pg_temp.afirmar((SELECT COUNT(*) FROM usuarios WHERE lower(email) = 'teste_b@teste.invalid' AND ativo AND senha_hash IS NOT NULL) = 0,
                       '8.5 usuário bloqueado não passa na consulta de login');
SELECT pg_temp.afirmar((SELECT COUNT(*) FROM usuarios WHERE lower(email) = 'teste_c@teste.invalid' AND ativo AND senha_hash IS NOT NULL) = 0,
                       '8.6 convite pendente (sem senha) não passa na consulta de login');

-- 9. TOKENS (redefinição e convite) -----------------------------------------------------------------
INSERT INTO tokens_redefinicao_senha (usuario_id, token_hash, tipo, expira_em)
SELECT id, repeat('a', 64), 'convite', CURRENT_TIMESTAMP + INTERVAL '3 days' FROM usuarios WHERE email = 'teste_c@teste.invalid';
SELECT pg_temp.deve_falhar($$INSERT INTO tokens_redefinicao_senha (usuario_id, token_hash, tipo, expira_em)
    SELECT id, repeat('b', 64), 'qualquer', CURRENT_TIMESTAMP FROM usuarios WHERE email = 'teste_c@teste.invalid'$$,
    '23514', '9.1 tipo de token inválido é rejeitado');
SELECT pg_temp.deve_falhar($$INSERT INTO tokens_redefinicao_senha (usuario_id, token_hash, expira_em)
    SELECT id, 'curto', CURRENT_TIMESTAMP FROM usuarios WHERE email = 'teste_c@teste.invalid'$$,
    '23514', '9.2 hash de token com tamanho/formato errado é rejeitado');
SELECT pg_temp.deve_falhar($$INSERT INTO tokens_redefinicao_senha (usuario_id, token_hash, expira_em)
    SELECT id, repeat('a', 64), CURRENT_TIMESTAMP FROM usuarios WHERE email = 'teste_c@teste.invalid'$$,
    '23505', '9.3 hash de token repetido é rejeitado');
WITH c1 AS (UPDATE tokens_redefinicao_senha SET usado_em = CURRENT_TIMESTAMP
            WHERE token_hash = repeat('a', 64) AND usado_em IS NULL AND expira_em > CURRENT_TIMESTAMP RETURNING 1)
SELECT pg_temp.afirmar((SELECT COUNT(*) FROM c1) = 1, '9.4 primeiro consumo do token funciona (1 linha)');
WITH c2 AS (UPDATE tokens_redefinicao_senha SET usado_em = CURRENT_TIMESTAMP
            WHERE token_hash = repeat('a', 64) AND usado_em IS NULL AND expira_em > CURRENT_TIMESTAMP RETURNING 1)
SELECT pg_temp.afirmar((SELECT COUNT(*) FROM c2) = 0, '9.5 segundo consumo do mesmo token não atualiza nada (uso único)');

-- 10. CONFIGURAÇÕES ----------------------------------------------------------------------------------
SELECT pg_temp.deve_falhar($$UPDATE configuracoes SET limite_upload_mb = 26$$, '23514', '10.1 limite de upload acima de 25 MB é rejeitado');
SELECT pg_temp.deve_falhar($$UPDATE configuracoes SET limite_upload_mb = 0$$, '23514', '10.2 limite de upload abaixo de 1 MB é rejeitado');
SELECT pg_temp.deve_falhar($$UPDATE configuracoes SET tipos_arquivo = '{}'$$, '23514', '10.3 lista de tipos vazia é rejeitada');
SELECT pg_temp.deve_falhar($$UPDATE configuracoes SET tipos_arquivo = ARRAY['.pdf']$$, '23514', '10.4 extensão com ponto é rejeitada');
SELECT pg_temp.deve_falhar($$UPDATE configuracoes SET tipos_arquivo = ARRAY['PDF']$$, '23514', '10.5 extensão em maiúsculas é rejeitada');
SELECT pg_temp.deve_falhar($$INSERT INTO configuracoes (id) VALUES (FALSE)$$, '23514', '10.6 não existe segunda linha de configuração');
SELECT pg_temp.deve_falhar($$INSERT INTO configuracoes (id) VALUES (TRUE)$$, '23505', '10.7 linha única também por chave primária');
UPDATE configuracoes SET limite_upload_mb = 10, tipos_arquivo = ARRAY['pdf', 'png'];
SELECT pg_temp.afirmar((SELECT limite_upload_mb FROM configuracoes) = 10 AND (SELECT cardinality(tipos_arquivo) FROM configuracoes) = 2,
                       '10.8 configuração válida é salva');

-- 11. PERFIS E PERMISSÕES ------------------------------------------------------------------------------
SELECT pg_temp.deve_falhar($$INSERT INTO permissoes (codigo, descricao) VALUES ('t:perm', 'duplicada')$$, '23505', '11.1 código de permissão duplicado é rejeitado');
SELECT pg_temp.deve_falhar($$INSERT INTO perfil_permissoes (perfil_id, permissao_id)
    SELECT p.id, pe.id FROM perfis_acesso p, permissoes pe WHERE p.codigo = 't_perfil' AND pe.codigo = 't:perm'$$,
    '23505', '11.2 vínculo perfil-permissão duplicado é rejeitado');
-- substituir o conjunto de permissões de um perfil (PUT /admin/perfis/:id/permissoes)
DELETE FROM perfil_permissoes WHERE perfil_id = (SELECT id FROM perfis_acesso WHERE codigo = 't_perfil');
INSERT INTO perfil_permissoes (perfil_id, permissao_id)
SELECT (SELECT id FROM perfis_acesso WHERE codigo = 't_perfil'), id FROM permissoes WHERE codigo = ANY(ARRAY['t:perm']);
SELECT pg_temp.afirmar((SELECT COUNT(*) FROM perfil_permissoes WHERE perfil_id = (SELECT id FROM perfis_acesso WHERE codigo = 't_perfil')) = 1,
                       '11.3 substituição do conjunto de permissões de um perfil');
DELETE FROM permissoes WHERE codigo = 't:perm';
SELECT pg_temp.afirmar((SELECT COUNT(*) FROM perfil_permissoes WHERE perfil_id = (SELECT id FROM perfis_acesso WHERE codigo = 't_perfil')) = 0,
                       '11.4 apagar uma permissão remove os vínculos com perfis');

ROLLBACK;
\echo
\echo TODOS OS TESTES PASSARAM (nenhuma alteração foi gravada: ROLLBACK)
