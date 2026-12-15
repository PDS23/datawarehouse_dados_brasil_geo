-- Controle das migrações do esquema (painel de administração, fase 5b).
--
-- Quando o repositório muda a ESTRUTURA do banco (tabela, coluna, view, função), quem já tem o banco instalado precisa receber a mudança sem perder dado. Cada mudança
-- vira um arquivo numerado em db/migracoes/ (0001_nome.sql, 0002_...), aplicado uma única vez, em ordem, por db/manutencao/migrar_esquema.ps1. Esta tabela guarda
-- quais já foram aplicadas e o hash do arquivo naquele momento (para avisar se alguém editou um arquivo já aplicado).
--
-- Uma instalação nova (db/instalar.ps1) já nasce com a estrutura mais recente, então marca todas as migrações existentes como aplicadas, sem rodá-las.
-- Quem escreve é o script, que roda no computador como administrador do banco; o painel só lê.

CREATE TABLE IF NOT EXISTS catalogo.migracoes (
    arquivo            text PRIMARY KEY,                         -- nome do arquivo em db/migracoes (ex.: 0001_coluna_nova.sql)
    hash               text NOT NULL,                            -- SHA-256 do conteúdo (fins de linha normalizados) no momento da aplicação
    aplicada_em        timestamptz NOT NULL DEFAULT now(),
    aplicada_por       text NOT NULL DEFAULT session_user,
    marcada_sem_rodar  boolean NOT NULL DEFAULT false            -- true = registrada como já incluída na instalação, sem executar o arquivo
);
COMMENT ON TABLE catalogo.migracoes IS 'Migrações do esquema já aplicadas neste banco (arquivos de db/migracoes), com o hash de cada uma. Fase 5b do painel.';

GRANT SELECT ON catalogo.migracoes TO administradores;
