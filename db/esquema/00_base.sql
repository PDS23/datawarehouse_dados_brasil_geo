-- Base do banco: extensões, schemas, papéis de leitura e as tabelas que todas as fontes usam (dimensões territoriais, registro de fontes e catálogo).
-- Rodar como administrador (postgres), PRIMEIRO, num banco vazio (db/instalar.ps1 faz a ordem completa). Idempotente.
--
-- Senhas: nenhum papel tem senha aqui. Quem instala define as senhas fora do repositório (infra/scripts/criar_papel_etl.ps1 e senha_papel_servico.ps1).
-- O papel `etl` nasce em etl_base.sql e o `consulta_ia` em servicos/consulta_ia/sql/papel_consulta_ia.sql.

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS unaccent;

CREATE SCHEMA IF NOT EXISTS dim;          -- dimensões: territórios, fontes, bioma, unidades, culturas
CREATE SCHEMA IF NOT EXISTS catalogo;     -- o que há no banco: datasets, coletas, cargas, versões
CREATE SCHEMA IF NOT EXISTS vetorial;     -- fontes geoespaciais em vetor (espelhos versionados)
CREATE SCHEMA IF NOT EXISTS tabular;      -- fontes sem geometria (SIDRA, PAM, lista suja)
CREATE SCHEMA IF NOT EXISTS resultados;   -- derivados calculados sob demanda
CREATE SCHEMA IF NOT EXISTS analises;     -- espaço das pessoas que analisam (cada uma cria objetos aqui)

-- Papéis de leitura (sem senha): `leitura` e `geoserver` entram por login; `analistas` é um grupo para quem analisa.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'leitura') THEN CREATE ROLE leitura LOGIN; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'geoserver') THEN CREATE ROLE geoserver LOGIN; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analistas') THEN CREATE ROLE analistas NOLOGIN; END IF;
END $$;

GRANT USAGE ON SCHEMA public TO leitura, geoserver;
GRANT USAGE ON SCHEMA dim, catalogo, vetorial, tabular, resultados TO leitura, geoserver, analistas;
GRANT USAGE, CREATE ON SCHEMA analises TO analistas;
GRANT USAGE ON SCHEMA analises TO leitura;
DO $$ BEGIN EXECUTE format('GRANT CONNECT ON DATABASE %I TO analistas', current_database()); END $$;

-- Tudo o que o administrador criar nestes schemas já nasce legível pelos papéis de leitura.
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA dim, catalogo, vetorial, tabular, resultados
    GRANT SELECT ON TABLES TO leitura, geoserver, analistas;

-- Fontes de dados (órgão que publica). As demais fontes se registram sozinhas no SQL da própria fonte.
CREATE TABLE IF NOT EXISTS dim.fontes (
    id_fonte  smallserial PRIMARY KEY,
    nome      text NOT NULL UNIQUE,
    sigla     text,
    url       text,
    descricao text
);
INSERT INTO dim.fontes (nome, sigla, url, descricao)
SELECT v.nome, v.sigla, v.url, v.descricao
FROM (VALUES
    ('INPE/TerraBrasilis', 'INPE', 'https://terrabrasilis.dpi.inpe.br', 'Instituto Nacional de Pesquisas Espaciais - monitoramento de desmatamento (PRODES/DETER)'),
    ('IBGE', 'IBGE', 'https://www.ibge.gov.br', 'Instituto Brasileiro de Geografia e Estatistica - malhas territoriais e informacoes ambientais (biomas, geologia, geomorfologia, pedologia, vegetacao)'),
    ('Sistema Nacional de Cadastro Ambiental Rural', 'SICAR', 'https://www.car.gov.br', 'Cadastro Ambiental Rural, gerido pelo Servico Florestal Brasileiro (SFB)'),
    ('MapBiomas', 'MapBiomas', 'https://brasil.mapbiomas.org', 'Rede colaborativa de mapeamento de uso e cobertura do solo no Brasil')
) AS v(nome, sigla, url, descricao)
WHERE NOT EXISTS (SELECT 1 FROM dim.fontes f WHERE f.nome = v.nome);

-- Territórios. A geometria vem do pipeline do IBGE (fontes/ibge/municipios): estados e municípios são acrescentados por ele.
CREATE TABLE IF NOT EXISTS dim.estados (
    id_estado     smallint PRIMARY KEY,
    cd_uf         character(2),
    nome_uf       text NOT NULL,
    sigla_uf      character(2) NOT NULL UNIQUE,
    cd_regiao     character(1),
    nome_regiao   text,
    sigla_regiao  character(2),
    area_km2      numeric,
    geom          geometry(MultiPolygon, 4674),
    id_fonte      smallint REFERENCES dim.fontes (id_fonte),
    importado_em  date,
    ano_malha     smallint
);
CREATE INDEX IF NOT EXISTS idx_estados_geom ON dim.estados USING gist (geom);
-- As 27 UFs (códigos do IBGE; não mudam). A geometria entra com o pipeline do IBGE (--geometria); ele não cria UF, só municípios.
INSERT INTO dim.estados (id_estado, cd_uf, nome_uf, sigla_uf, cd_regiao, nome_regiao, sigla_regiao, id_fonte, importado_em)
SELECT v.id, v.id::text, v.nome, v.sigla, v.cr, v.nr, v.sr, (SELECT id_fonte FROM dim.fontes WHERE nome = 'IBGE'), CURRENT_DATE
FROM (VALUES
    (11, 'Rondônia', 'RO', '1', 'Norte', 'N'),
    (12, 'Acre', 'AC', '1', 'Norte', 'N'),
    (13, 'Amazonas', 'AM', '1', 'Norte', 'N'),
    (14, 'Roraima', 'RR', '1', 'Norte', 'N'),
    (15, 'Pará', 'PA', '1', 'Norte', 'N'),
    (16, 'Amapá', 'AP', '1', 'Norte', 'N'),
    (17, 'Tocantins', 'TO', '1', 'Norte', 'N'),
    (21, 'Maranhão', 'MA', '2', 'Nordeste', 'NE'),
    (22, 'Piauí', 'PI', '2', 'Nordeste', 'NE'),
    (23, 'Ceará', 'CE', '2', 'Nordeste', 'NE'),
    (24, 'Rio Grande do Norte', 'RN', '2', 'Nordeste', 'NE'),
    (25, 'Paraíba', 'PB', '2', 'Nordeste', 'NE'),
    (26, 'Pernambuco', 'PE', '2', 'Nordeste', 'NE'),
    (27, 'Alagoas', 'AL', '2', 'Nordeste', 'NE'),
    (28, 'Sergipe', 'SE', '2', 'Nordeste', 'NE'),
    (29, 'Bahia', 'BA', '2', 'Nordeste', 'NE'),
    (31, 'Minas Gerais', 'MG', '3', 'Sudeste', 'SE'),
    (32, 'Espírito Santo', 'ES', '3', 'Sudeste', 'SE'),
    (33, 'Rio de Janeiro', 'RJ', '3', 'Sudeste', 'SE'),
    (35, 'São Paulo', 'SP', '3', 'Sudeste', 'SE'),
    (41, 'Paraná', 'PR', '4', 'Sul', 'S'),
    (42, 'Santa Catarina', 'SC', '4', 'Sul', 'S'),
    (43, 'Rio Grande do Sul', 'RS', '4', 'Sul', 'S'),
    (50, 'Mato Grosso do Sul', 'MS', '5', 'Centro-oeste', 'CO'),
    (51, 'Mato Grosso', 'MT', '5', 'Centro-oeste', 'CO'),
    (52, 'Goiás', 'GO', '5', 'Centro-oeste', 'CO'),
    (53, 'Distrito Federal', 'DF', '5', 'Centro-oeste', 'CO')
) AS v(id, nome, sigla, cr, nr, sr)
WHERE NOT EXISTS (SELECT 1 FROM dim.estados e WHERE e.id_estado = v.id);

CREATE TABLE IF NOT EXISTS dim.municipios (
    id_municipio   integer PRIMARY KEY,
    nome_municipio text NOT NULL,
    id_estado      smallint REFERENCES dim.estados (id_estado),
    sigla_uf       text,
    area_km2       numeric,
    geom           geometry(MultiPolygon, 4674),
    id_fonte       smallint REFERENCES dim.fontes (id_fonte),
    importado_em   date DEFAULT CURRENT_DATE,
    ano_malha      smallint
);
CREATE INDEX IF NOT EXISTS idx_municipios_geom ON dim.municipios USING gist (geom);
CREATE INDEX IF NOT EXISTS idx_municipios_id_estado ON dim.municipios (id_estado);

-- Biomas do IBGE (os sete). A geometria dos biomas ainda não tem pipeline: a coluna fica vazia numa instalação nova.
CREATE TABLE IF NOT EXISTS dim.biomas (
    id_bioma     smallint PRIMARY KEY,
    codigo_bioma text,
    nome_bioma   text NOT NULL UNIQUE,
    geom         geometry(MultiPolygon, 4674),
    id_fonte     smallint REFERENCES dim.fontes (id_fonte),
    importado_em date
);
CREATE INDEX IF NOT EXISTS idx_biomas_geom ON dim.biomas USING gist (geom);
INSERT INTO dim.biomas (id_bioma, codigo_bioma, nome_bioma, id_fonte, importado_em)
SELECT v.id, v.id::text, v.nome, (SELECT id_fonte FROM dim.fontes WHERE nome = 'IBGE'), CURRENT_DATE
FROM (VALUES (1, 'Amazônia'), (2, 'Caatinga'), (3, 'Cerrado'), (4, 'Mata Atlântica'), (5, 'Pampa'), (6, 'Pantanal'), (7, 'Ilhas Oceânicas')) AS v(id, nome)
WHERE NOT EXISTS (SELECT 1 FROM dim.biomas b WHERE b.id_bioma = v.id);

-- Catálogo: uma linha por conjunto de dados, por coleta e por coluna de origem.
CREATE TABLE IF NOT EXISTS catalogo.datasets (
    id               serial PRIMARY KEY,
    nome             text NOT NULL,
    tipo             text NOT NULL CHECK (tipo IN ('vetor', 'raster', 'tabular')),
    id_fonte         smallint REFERENCES dim.fontes (id_fonte),
    schema_tabela    text,
    caminho_arquivo  text,
    cobertura        geometry(Geometry, 4674),
    ano_referencia   integer,
    data_importacao  date,
    licenca          text,
    observacoes      text
);

CREATE TABLE IF NOT EXISTS catalogo.coletas (
    id                   bigserial PRIMARY KEY,
    dataset              text NOT NULL,
    recorte              text NOT NULL,
    fonte                text NOT NULL,
    url                  text,
    metodo               text,
    coletado_em          timestamptz NOT NULL DEFAULT now(),
    total_anunciado      bigint,
    linhas_lidas         bigint,
    novos                bigint,
    versoes_novas        bigint,
    fechados             bigint,
    inalterados          bigint,
    id_carga             bigint,
    observacao           text,
    edicao               text,
    reabertos            bigint,
    versao_na_fonte      text,
    versao_na_fonte_tipo text
);
CREATE INDEX IF NOT EXISTS idx_coletas_dataset_recorte ON catalogo.coletas (dataset, recorte, coletado_em DESC);

CREATE TABLE IF NOT EXISTS catalogo.coletas_duplicados (
    id                       bigserial PRIMARY KEY,
    dataset                  text NOT NULL,
    recorte                  text NOT NULL,
    cod_imovel               text NOT NULL,
    fid_mantido              text NOT NULL,
    fid_descartado           text NOT NULL,
    status_mantido           text,
    status_descartado        text,
    condicao_mantida         text,
    condicao_descartada      text,
    dat_criacao_mantida      timestamptz,
    dat_criacao_descartada   timestamptz,
    dat_atualizacao_mantida  timestamptz,
    dat_atualizacao_descartada timestamptz,
    regra                    text NOT NULL,
    id_carga                 bigint,
    coletado_em              timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_coletas_duplicados_cod ON catalogo.coletas_duplicados (cod_imovel);

CREATE TABLE IF NOT EXISTS catalogo.mapa_colunas (
    tabela     text NOT NULL,
    coluna     text NOT NULL,
    origem     text NOT NULL,
    fonte      text NOT NULL,
    observacao text,
    PRIMARY KEY (tabela, coluna)
);

-- O papel `etl` ganha as permissões destas tabelas em etl_base.sql (que roda em seguida).
