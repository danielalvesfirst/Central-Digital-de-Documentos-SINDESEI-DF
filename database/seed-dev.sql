-- Dados FICTÍCIOS só para desenvolvimento/testes da API (usuários, grupo, autorização, favorito).
-- Rode DEPOIS de seed.sql. NÃO use em produção.
-- Os usuários têm senha_hash NULL (convite pendente): ninguém consegue fazer login com eles,
-- então não existe senha padrão. Para testar login, defina um hash gerado pelo backend em ambiente local.
BEGIN;
SET search_path TO app_sindesei, public;

INSERT INTO usuarios (nome, email, cargo, departamento_id, perfil_id)
SELECT v.nome, v.email, v.cargo,
       (SELECT id FROM departamentos WHERE nome = v.depto),
       (SELECT id FROM perfis_acesso WHERE codigo = v.perfil)
FROM (VALUES
 ('Admin de Teste',   'admin@exemplo.invalid',    'Gestor documental', 'Gestão Documental', 'administrador'),
 ('Maria de Teste',   'maria@exemplo.invalid',    'Analista',          'Jurídico',          'usuario_comum'),
 ('Joao de Teste',    'joao@exemplo.invalid',     'Assistente',        'Administrativo',    'usuario_comum')
) AS v(nome, email, cargo, depto, perfil)
ON CONFLICT (lower(email)) DO NOTHING;

INSERT INTO grupos (nome, descricao) VALUES ('Diretoria (teste)', 'Grupo fictício para testar autorização por grupo.')
ON CONFLICT (nome) DO NOTHING;

INSERT INTO grupo_membros (grupo_id, usuario_id)
SELECT g.id, u.id FROM grupos g, usuarios u
WHERE g.nome = 'Diretoria (teste)' AND lower(u.email) = 'maria@exemplo.invalid'
ON CONFLICT DO NOTHING;

-- O documento confidencial de exemplo: autorizado ao grupo Diretoria (Maria é membro; João não).
INSERT INTO documento_autorizacoes (documento_id, grupo_id, concedido_por)
SELECT d.id, g.id, (SELECT id FROM usuarios WHERE lower(email) = 'admin@exemplo.invalid')
FROM documentos d, grupos g
WHERE d.titulo = 'Relatório financeiro confidencial - exemplo' AND g.nome = 'Diretoria (teste)'
ON CONFLICT DO NOTHING;

INSERT INTO favoritos (usuario_id, documento_id)
SELECT u.id, d.id FROM usuarios u, documentos d
WHERE lower(u.email) = 'maria@exemplo.invalid' AND d.titulo = 'Ata de reunião administrativa - exemplo'
ON CONFLICT DO NOTHING;

INSERT INTO auditoria (usuario_id, usuario_nome, documento_id, acao, entidade, entidade_id, entidade_nome)
SELECT u.id, u.nome, d.id, 'documento.acesso.concessao', 'documento', d.id::text, d.titulo
FROM usuarios u, documentos d
WHERE lower(u.email) = 'admin@exemplo.invalid' AND d.titulo = 'Relatório financeiro confidencial - exemplo'
  AND NOT EXISTS (SELECT 1 FROM auditoria a WHERE a.acao = 'documento.acesso.concessao' AND a.entidade_id = d.id::text);

COMMIT;
