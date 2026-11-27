-- Dados de referência e fictícios para desenvolvimento. Não contém usuários nem senhas de login.
-- Use em banco NOVO (ou logo após a migração). Não rode de novo em produção depois que a
-- administração editar categorias ou permissões: os perfis/permissões voltariam ao padrão.
BEGIN;
SET search_path TO app_sindesei, public;

INSERT INTO departamentos (nome) VALUES
 ('Administrativo'), ('Comunicação'), ('Jurídico'), ('Gestão Documental')
ON CONFLICT (nome) DO NOTHING;

-- Os dois níveis do requisito da instituição (docs/API-ADMIN.md) + Editor como exemplo.
-- Perfis e permissões são configuráveis pela tela de administração.
INSERT INTO perfis_acesso (codigo, nome, descricao) VALUES
 ('administrador', 'Administrador', 'Gerencia usuários, permissões e o acesso aos documentos, inclusive os confidenciais.'),
 ('editor', 'Editor', 'Visualiza, cadastra e edita documentos.'),
 ('usuario_comum', 'Usuário comum', 'Visualiza documentos de acesso geral e os confidenciais para os quais foi autorizado.')
ON CONFLICT (codigo) DO UPDATE
SET nome = EXCLUDED.nome, descricao = EXCLUDED.descricao;

-- Códigos exatamente como o frontend usa em GET /me (docs/API-ADMIN.md).
INSERT INTO permissoes (codigo, descricao) VALUES
 ('documentos:visualizar', 'Visualizar documentos'),
 ('documentos:cadastrar', 'Cadastrar documentos'),
 ('documentos:editar', 'Editar documentos'),
 ('documentos:excluir', 'Excluir documentos'),
 ('documentos:permissoes', 'Gerenciar acesso aos documentos (classificação e autorizações)'),
 ('usuarios:gerenciar', 'Gerenciar usuários e perfis'),
 ('auditoria:consultar', 'Consultar a auditoria e o histórico dos documentos'),
 ('configuracoes:administrar', 'Administrar categorias e configurações gerais')
ON CONFLICT (codigo) DO UPDATE SET descricao = EXCLUDED.descricao;

-- Matriz inicial demonstrativa. Confirmar a matriz real com o SINDESEI.
INSERT INTO perfil_permissoes (perfil_id, permissao_id)
SELECT p.id, pe.id
FROM perfis_acesso p
JOIN permissoes pe ON (
    p.codigo = 'administrador'
 OR (p.codigo = 'editor' AND pe.codigo IN ('documentos:visualizar','documentos:cadastrar','documentos:editar'))
 OR (p.codigo = 'usuario_comum' AND pe.codigo = 'documentos:visualizar')
)
ON CONFLICT DO NOTHING;

-- DO NOTHING: se a administração já editou uma categoria, o seed não desfaz a edição.
INSERT INTO categorias (id, nome, descricao, ordem) VALUES
 ('atas', 'Atas', 'Registro de reuniões e decisões.', 1),
 ('comunicacao', 'Comunicação', 'Materiais e comunicados institucionais.', 2),
 ('convencoes', 'Convenções coletivas', 'Acordos e normas trabalhistas.', 3),
 ('administrativos', 'Documentos administrativos', 'Gestão interna e documentos do sindicato.', 4),
 ('eventos', 'Eventos', 'Informações sobre eventos e atividades.', 5),
 ('oficios', 'Ofícios', 'Comunicações oficiais e formais.', 6),
 ('parcerias', 'Parcerias e convênios', 'Acordos com instituições parceiras.', 7),
 ('relatorios', 'Relatórios', 'Dados, análises e resultados.', 8)
ON CONFLICT (id) DO NOTHING;

INSERT INTO documentos (titulo, categoria_id, data_documento, assunto, descricao, classificacao)
SELECT v.titulo, v.categoria_id, v.data_documento, v.assunto, v.descricao, v.classificacao
FROM (VALUES
 ('Ata de reunião administrativa - exemplo', 'atas', DATE '2026-09-15', 'Reunião administrativa', 'Registro fictício para validar a listagem e o detalhe de documentos.', 'geral'),
 ('Comunicado institucional de exemplo', 'comunicacao', DATE '2026-09-20', 'Comunicado aos associados', 'Conteúdo demonstrativo; substituir por documento autorizado antes de produção.', 'geral'),
 ('Convenção coletiva - referência de teste', 'convencoes', DATE '2026-08-01', 'Normas trabalhistas', 'Registro fictício para testar filtro por categoria.', 'geral'),
 ('Checklist administrativo - exemplo', 'administrativos', DATE '2026-10-01', 'Rotina administrativa', 'Exemplo de documento sem arquivo anexado.', 'geral'),
 ('Calendário de eventos - exemplo', 'eventos', DATE '2026-10-10', 'Agenda institucional', 'Dados de teste para a página inicial.', 'geral'),
 ('Relatório mensal demonstrativo', 'relatorios', DATE '2026-10-15', 'Indicadores mensais', 'Relatório fictício sem dados pessoais.', 'geral'),
 ('Relatório financeiro confidencial - exemplo', 'relatorios', DATE '2026-11-05', 'Dados financeiros reservados', 'Documento fictício CONFIDENCIAL para testar autorizações.', 'confidencial')
) AS v(titulo, categoria_id, data_documento, assunto, descricao, classificacao)
WHERE NOT EXISTS (SELECT 1 FROM documentos d WHERE d.titulo = v.titulo);

INSERT INTO palavras_chave (termo, termo_normalizado)
VALUES
 ('reunião', 'reuniao'),
 ('administrativo', 'administrativo'),
 ('comunicado', 'comunicado'),
 ('associados', 'associados'),
 ('normas trabalhistas', 'normas trabalhistas'),
 ('rotina', 'rotina'),
 ('eventos', 'eventos'),
 ('indicadores', 'indicadores'),
 ('mensal', 'mensal'),
 ('financeiro', 'financeiro')
ON CONFLICT (termo_normalizado) DO UPDATE SET termo = EXCLUDED.termo;

INSERT INTO documento_palavras_chave (documento_id, palavra_chave_id)
SELECT d.id, p.id
FROM (VALUES
 ('Ata de reunião administrativa - exemplo', 'reuniao'),
 ('Ata de reunião administrativa - exemplo', 'administrativo'),
 ('Comunicado institucional de exemplo', 'comunicado'),
 ('Comunicado institucional de exemplo', 'associados'),
 ('Convenção coletiva - referência de teste', 'normas trabalhistas'),
 ('Checklist administrativo - exemplo', 'rotina'),
 ('Calendário de eventos - exemplo', 'eventos'),
 ('Relatório mensal demonstrativo', 'indicadores'),
 ('Relatório mensal demonstrativo', 'mensal'),
 ('Relatório financeiro confidencial - exemplo', 'financeiro')
) AS x(titulo, termo_normalizado)
JOIN documentos d ON d.titulo = x.titulo
JOIN palavras_chave p ON p.termo_normalizado = x.termo_normalizado
ON CONFLICT DO NOTHING;

COMMIT;
