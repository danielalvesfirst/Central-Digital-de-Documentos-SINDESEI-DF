-- SINDESEI-DF | Migração 003: limite de tentativas compartilhado entre processos.
-- Para bancos que já existem. Pode ser rodada mais de uma vez e não altera dados.
--   flask --app backend.app atualizar-banco
BEGIN;
SET LOCAL search_path TO app_sindesei, public;

-- Uma linha por tentativa de login, troca ou recuperação de senha. "chave" é um hash.
CREATE TABLE IF NOT EXISTS tentativas (
    chave CHAR(64) NOT NULL,
    criada_em TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS ix_tentativas_chave ON tentativas(chave, criada_em);
CREATE INDEX IF NOT EXISTS ix_tentativas_data ON tentativas(criada_em);

COMMIT;
