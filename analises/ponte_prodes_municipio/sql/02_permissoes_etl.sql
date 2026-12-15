-- Permissões para o executor do painel completar a ponte (scripts/atualizar_ponte_municipio.py): o papel `etl` só ACRESCENTA pares e registra o resultado.
-- Idempotente (pode rodar de novo). Rodar como postgres, depois de 01_estrutura.sql. O `etl` já tinha SELECT e DELETE nesta tabela (retenção).
--
-- Por que uma função própria e não catalogo.registrar_resultado(): ela só deixa registrar quem é dono da tabela (aqui, o postgres) e confere isso pelo
-- session_user, que dentro de uma função SECURITY DEFINER continua sendo o etl. Em vez de conceder ao etl o direito de registrar QUALQUER resultado,
-- esta função registra uma coisa só (esta ponte, com a versão atual do PRODES), com a mesma linha que registrar_resultado grava.

GRANT INSERT ON resultados.prodes_municipio TO etl;
GRANT USAGE ON SEQUENCE resultados.prodes_municipio_id_seq TO etl;

CREATE OR REPLACE FUNCTION catalogo.registrar_ponte_prodes_municipio() RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = catalogo, pg_catalog AS $$
DECLARE
    atuais jsonb;
    vb record;
    novo bigint;
BEGIN
    SELECT jsonb_build_object('vetorial.prodes_desmatamento', max(versao)) INTO atuais
      FROM catalogo.versoes_fonte WHERE dataset = 'vetorial.prodes_desmatamento' HAVING count(*) > 0;
    IF atuais IS NULL THEN
        RAISE EXCEPTION 'o PRODES ainda nao tem versao em catalogo.versoes_fonte: o resultado nao foi registrado';
    END IF;
    SELECT versao, pendente INTO vb FROM catalogo.versao_banco_atual();
    INSERT INTO catalogo.resultados_registrados (tabela, registrado_por, descricao, versao_banco, banco_pendente, fontes_declaradas, fontes)
    VALUES ('resultados.prodes_municipio', session_user,
            'Ponte PRODES x municipio: um par por poligono vigente do PRODES e municipio de dim.municipios que ele toca (ST_Intersects).',
            vb.versao, vb.pendente, true, atuais)
    RETURNING id INTO novo;
    RETURN novo;
END $$;

REVOKE ALL ON FUNCTION catalogo.registrar_ponte_prodes_municipio() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalogo.registrar_ponte_prodes_municipio() TO etl;
