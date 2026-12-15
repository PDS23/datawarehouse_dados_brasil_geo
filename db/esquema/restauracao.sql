-- Registro dos testes de restauração de backup (painel de administração, fase 5).
--
-- Um backup só vale depois de restaurado. O script db/manutencao/testar_restauracao.ps1 restaura um backup num servidor PostgreSQL descartável (um
-- contêiner que nasce e morre só para o teste, sem tocar neste banco), confere o resultado e grava uma linha aqui. O painel mostra o último teste de
-- cada backup na tela Backups. Quem escreve é o script, que roda no computador como administrador do banco; o painel e o executor só leem.

CREATE TABLE IF NOT EXISTS catalogo.testes_restauracao (
    id                     bigserial PRIMARY KEY,
    backup                 text NOT NULL,            -- nome da pasta do backup testado (AAAAMMDD-HHMMSS[-etiqueta])
    iniciado_em            timestamptz NOT NULL,
    concluido_em           timestamptz,
    ok                     boolean NOT NULL,
    duracao_min            numeric(8, 1),
    tamanho_gb             numeric(8, 2),            -- tamanho do backup testado
    tabelas_no_dump        integer,                  -- tabelas listadas no índice do dump
    tabelas_ausentes       integer,                  -- dessas, quantas não existem depois de restaurar
    erros_restauracao      integer,                  -- linhas de erro do pg_restore
    linhas_tabelas_grandes jsonb,                    -- contagem de linhas das tabelas grandes depois de restaurar, para conferir que não vieram vazias
    detalhe                text,                     -- o que deu errado, em texto
    executado_por          text NOT NULL DEFAULT session_user
);
COMMENT ON TABLE catalogo.testes_restauracao IS 'Testes de restauração de backup: cada linha é uma tentativa de restaurar um backup num servidor descartável e conferir o resultado (fase 5 do painel).';
CREATE INDEX IF NOT EXISTS testes_restauracao_backup_idx ON catalogo.testes_restauracao (backup, iniciado_em DESC);

GRANT SELECT ON catalogo.testes_restauracao TO administradores;
