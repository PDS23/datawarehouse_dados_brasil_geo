-- Estrutura da ponte PRODES x município: tabela vazia, índices, chaves estrangeiras, view e permissões.
-- Roda na instalação do zero (db/instalar.ps1), depois das dimensões territoriais e do PRODES. Num banco que já tem a ponte NÃO se roda de novo.
-- O conteúdo (um par por polígono vigente e município que ele toca) vem de analises/ponte_prodes_municipio/scripts/atualizar_ponte_municipio.ps1.
-- Método e razões do desenho: construir_ponte_municipio.sql e docs/ARQUITETURA.md ("Padrão: relação espacial N:N = tabela-ponte + view").
CREATE TABLE resultados.prodes_municipio (
    id           bigserial PRIMARY KEY,
    id_prodes    bigint  NOT NULL,
    id_municipio integer NOT NULL,
    calculado_em date    NOT NULL DEFAULT CURRENT_DATE
);
CREATE UNIQUE INDEX uq_prodes_municipio ON resultados.prodes_municipio (id_prodes, id_municipio);
CREATE INDEX idx_prodes_municipio_id_municipio ON resultados.prodes_municipio (id_municipio);
ALTER TABLE resultados.prodes_municipio ADD CONSTRAINT fk_prodes_municipio_prodes
    FOREIGN KEY (id_prodes) REFERENCES vetorial.prodes_desmatamento (id);
ALTER TABLE resultados.prodes_municipio ADD CONSTRAINT fk_prodes_municipio_municipio
    FOREIGN KEY (id_municipio) REFERENCES dim.municipios (id_municipio);

-- View para o GeoServer: id_municipio como coluna comum (o filtro por chave funciona em qualquer cliente). Só polígonos vigentes.
-- Polígono que cruza divisa aparece uma vez por município tocado; id_ponte identifica a linha.
CREATE VIEW vetorial.v_prodes_municipio AS
SELECT b.id AS id_ponte, b.id_municipio, p.id AS id_prodes, p.year, p.main_class, p.class_name, p.area_km, p.image_date,
       p.id_bioma, p.id_estado, p.geom
FROM resultados.prodes_municipio b
JOIN vetorial.prodes_desmatamento p ON p.id = b.id_prodes AND p.vigente_ate IS NULL;

GRANT SELECT ON resultados.prodes_municipio TO leitura, geoserver, equipe;
GRANT SELECT ON vetorial.v_prodes_municipio TO leitura, geoserver, equipe;
