-- Domínios e regiões naturais dos biomas do Brasil (IBGE, 1:250.000, edição 2025) e a geometria de dim.biomas. Idempotente.
-- Rodar como postgres (o etl só tem DML):
--   .\infra\scripts\dw.ps1 psql -Arquivo fontes/ibge/biomas/sql/01_tabelas.sql
--
-- Duas tabelas de polígonos, uma por camada do zip do IBGE, com as colunas do banco em português (o mapa de nomes está em config.yaml).
-- São camadas de referência de uma publicação (não uma fonte viva): o pipeline carrega a edição quando a tabela está vazia e, com a tabela cheia,
-- só compara e relata. Por isso não são espelhos versionados.
-- A geometria de dim.biomas (um multipolígono por bioma) é a união dos domínios naturais do bioma.

INSERT INTO dim.fontes (nome, sigla, url, descricao)
SELECT 'IBGE', 'IBGE', 'https://www.ibge.gov.br', 'Instituto Brasileiro de Geografia e Estatistica'
WHERE NOT EXISTS (SELECT 1 FROM dim.fontes WHERE nome = 'IBGE');

CREATE TABLE IF NOT EXISTS vetorial.ibge_dominios_naturais (
    id             serial PRIMARY KEY,
    codigo_bioma   text,     -- fonte: cd_bm
    nome_bioma     text,     -- fonte: nm_bm
    codigo_dominio text,     -- fonte: cd_dm_nat (chave)
    nome_dominio   text,     -- fonte: nm_dm_nat
    tipo_dominio   text,     -- fonte: tp_dm_nat
    geom           geometry(MultiPolygon, 4674),
    id_fonte       smallint REFERENCES dim.fontes (id_fonte),
    importado_em   date
);
CREATE INDEX IF NOT EXISTS idx_ibge_dominios_geom ON vetorial.ibge_dominios_naturais USING gist (geom);

CREATE TABLE IF NOT EXISTS vetorial.ibge_regioes_naturais (
    id                      serial PRIMARY KEY,
    codigo_bioma            text,     -- fonte: cd_bm
    nome_bioma              text,     -- fonte: nm_bm
    geologia_dominante      text,     -- fonte: gl_dom
    geomorfologia_dominante text,     -- fonte: gm_dom
    vegetacao_dominante     text,     -- fonte: vg_dom
    pedologia_dominante     text,     -- fonte: pd_dom
    codigo_dominio_fito     text,     -- fonte: cd_dm_fito
    nome_dominio_fito       text,     -- fonte: nm_dm_fito
    tipo_dominio_fito       text,     -- fonte: tp_dm_fito
    codigo_regiao_natural   text,     -- fonte: cd_reg_nat (chave)
    nome_regiao_natural     text,     -- fonte: nm_reg_nat
    tipo_regiao_natural     text,     -- fonte: tp_reg_nat
    geom                    geometry(MultiPolygon, 4674),
    id_fonte                smallint REFERENCES dim.fontes (id_fonte),
    importado_em            date
);
CREATE INDEX IF NOT EXISTS idx_ibge_regioes_geom ON vetorial.ibge_regioes_naturais USING gist (geom);

COMMENT ON TABLE vetorial.ibge_dominios_naturais IS 'Domínios naturais do IBGE (Biomas e Sistema Costeiro-Marinho 1:250 mil), polígonos.';
COMMENT ON COLUMN vetorial.ibge_dominios_naturais.id IS 'Identificador interno da linha (gerado pelo banco).';
COMMENT ON COLUMN vetorial.ibge_dominios_naturais.codigo_bioma IS 'Código do bioma.';
COMMENT ON COLUMN vetorial.ibge_dominios_naturais.nome_bioma IS 'Nome do bioma.';
COMMENT ON COLUMN vetorial.ibge_dominios_naturais.codigo_dominio IS 'Código do domínio natural.';
COMMENT ON COLUMN vetorial.ibge_dominios_naturais.nome_dominio IS 'Nome do domínio natural.';
COMMENT ON COLUMN vetorial.ibge_dominios_naturais.tipo_dominio IS 'Tipo do domínio (bioma, costeiro-marinho...).';
COMMENT ON COLUMN vetorial.ibge_dominios_naturais.geom IS 'Geometria em SIRGAS 2000 (EPSG:4674).';
COMMENT ON COLUMN vetorial.ibge_dominios_naturais.id_fonte IS 'Fonte do dado: aponta para dim.fontes (rastreabilidade).';
COMMENT ON COLUMN vetorial.ibge_dominios_naturais.importado_em IS 'Data em que a linha foi gravada pelo pipeline.';
COMMENT ON TABLE vetorial.ibge_regioes_naturais IS 'Regiões naturais do IBGE com geologia, geomorfologia, vegetação e pedologia dominantes.';
COMMENT ON COLUMN vetorial.ibge_regioes_naturais.id IS 'Identificador interno da linha (gerado pelo banco).';
COMMENT ON COLUMN vetorial.ibge_regioes_naturais.codigo_bioma IS 'Código do bioma.';
COMMENT ON COLUMN vetorial.ibge_regioes_naturais.nome_bioma IS 'Nome do bioma.';
COMMENT ON COLUMN vetorial.ibge_regioes_naturais.geologia_dominante IS 'Unidade geológica dominante.';
COMMENT ON COLUMN vetorial.ibge_regioes_naturais.geomorfologia_dominante IS 'Unidade geomorfológica dominante.';
COMMENT ON COLUMN vetorial.ibge_regioes_naturais.vegetacao_dominante IS 'Vegetação dominante.';
COMMENT ON COLUMN vetorial.ibge_regioes_naturais.pedologia_dominante IS 'Solo dominante.';
COMMENT ON COLUMN vetorial.ibge_regioes_naturais.codigo_dominio_fito IS 'Código do domínio fitogeográfico.';
COMMENT ON COLUMN vetorial.ibge_regioes_naturais.nome_dominio_fito IS 'Nome do domínio fitogeográfico.';
COMMENT ON COLUMN vetorial.ibge_regioes_naturais.tipo_dominio_fito IS 'Tipo do domínio fitogeográfico.';
COMMENT ON COLUMN vetorial.ibge_regioes_naturais.codigo_regiao_natural IS 'Código da região natural.';
COMMENT ON COLUMN vetorial.ibge_regioes_naturais.nome_regiao_natural IS 'Nome da região natural.';
COMMENT ON COLUMN vetorial.ibge_regioes_naturais.tipo_regiao_natural IS 'Tipo da região natural.';
COMMENT ON COLUMN vetorial.ibge_regioes_naturais.geom IS 'Geometria em SIRGAS 2000 (EPSG:4674).';
COMMENT ON COLUMN vetorial.ibge_regioes_naturais.id_fonte IS 'Fonte do dado: aponta para dim.fontes (rastreabilidade).';
COMMENT ON COLUMN vetorial.ibge_regioes_naturais.importado_em IS 'Data em que a linha foi gravada pelo pipeline.';

-- O pipeline (papel etl) grava as duas tabelas e preenche a geometria de dim.biomas.
GRANT SELECT, INSERT ON vetorial.ibge_dominios_naturais, vetorial.ibge_regioes_naturais TO etl;
GRANT USAGE ON SEQUENCE vetorial.ibge_dominios_naturais_id_seq, vetorial.ibge_regioes_naturais_id_seq TO etl;
GRANT MAINTAIN ON vetorial.ibge_dominios_naturais, vetorial.ibge_regioes_naturais TO etl;
GRANT UPDATE ON dim.biomas TO etl;
GRANT SELECT ON vetorial.ibge_dominios_naturais, vetorial.ibge_regioes_naturais TO leitura, geoserver, analistas;

SELECT 'vetorial.ibge_dominios_naturais' AS item, count(*)::text AS valor FROM vetorial.ibge_dominios_naturais
UNION ALL SELECT 'vetorial.ibge_regioes_naturais', count(*)::text FROM vetorial.ibge_regioes_naturais
UNION ALL SELECT 'dim.biomas sem geometria', count(*)::text FROM dim.biomas WHERE geom IS NULL;
