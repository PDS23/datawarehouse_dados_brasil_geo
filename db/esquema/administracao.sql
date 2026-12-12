-- Papel de administração do banco: o grupo `administradores`, que entra no painel de administração (servicos/painel).
--
-- O painel não guarda senha própria: a pessoa entra com o login do banco dela, e só entra se for membro de `administradores`.
-- Quem cria o login é o administrador do banco (db/manutencao/novo_administrador.sql); a senha é definida de forma interativa.
-- Assim o que cada pessoa pode fazer no painel é o que o banco permite a ela, e não há senha padrão.
--
-- Hoje o grupo só LÊ o catálogo (estado das fontes, cargas, versões). As permissões de escrita (mudar a configuração das fontes,
-- disparar atualização) entram junto com as telas que as usam, em fases seguintes do painel.
--
-- Idempotente. Rodar como postgres (db/instalar.ps1 já faz isso), depois de db/esquema/fontes.sql.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'administradores') THEN
        CREATE ROLE administradores NOLOGIN;
    END IF;
END $$;

COMMENT ON ROLE administradores IS 'Administradores do banco: entram no painel de administração (servicos/painel). Hoje só leem o catálogo; ver db/esquema/administracao.sql.';

GRANT CONNECT ON DATABASE data_warehouse TO administradores;
GRANT USAGE ON SCHEMA catalogo TO administradores;
GRANT SELECT ON catalogo.fontes_registro, catalogo.fontes_registro_tabelas, catalogo.fontes_config, catalogo.v_estado_fontes,
                catalogo.cargas, catalogo.tentativas_fonte, catalogo.versoes_fonte, catalogo.versoes_banco
      TO administradores;
