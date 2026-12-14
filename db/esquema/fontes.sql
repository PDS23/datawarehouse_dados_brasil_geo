-- Registro das fontes de dados, configuração por instalação e estado de cada fonte (base do painel de administração do banco).
--
-- Três tabelas e uma view, todas em `catalogo`:
--   catalogo.fontes_registro          o que cada fonte é e como executá-la. Espelho dos manifestos fontes/<órgão>/<fonte>/fonte.yaml
--                                     (carregado por db/esquema/fontes_registro_gerado.sql, gerado por db/manutencao/gerar_registro_fontes.py).
--   catalogo.fontes_registro_tabelas  as tabelas que cada fonte alimenta (schema.tabela).
--   catalogo.fontes_config            o que a pessoa que administra este banco decidiu: a fonte está ativa? entra na atualização agendada? de quanto em quanto tempo?
--                                     Nasce com tudo desligado; só o administrador liga, e nada é carregado sem pedido (regra "coleta só sob demanda").
--   catalogo.v_estado_fontes          uma linha por fonte: configuração, última carga, última tentativa, linhas vigentes e a situação.
--
-- Idempotente (CREATE ... IF NOT EXISTS / CREATE OR REPLACE). Rodar como postgres (db/instalar.ps1 já faz isso).

CREATE TABLE IF NOT EXISTS catalogo.fontes_registro (
    id                  text PRIMARY KEY CHECK (id ~ '^[a-z0-9_]+$'),
    nome                text NOT NULL,
    orgao               text NOT NULL,
    grupo               text NOT NULL,
    tipo_dado           text NOT NULL CHECK (tipo_dado IN ('vetorial', 'tabular', 'raster')),
    url                 text,
    descricao           text NOT NULL,
    pasta               text NOT NULL,
    comando             text[] NOT NULL,
    modo_de_carga       text NOT NULL CHECK (modo_de_carga IN ('completa', 'parametrizada', 'bloqueada')),
    agendada_no_codigo  boolean NOT NULL,
    parametros          text[] NOT NULL DEFAULT '{}',
    pipelines           text[] NOT NULL DEFAULT '{}',
    aviso               text,
    verificavel         boolean NOT NULL DEFAULT false,
    registrado_em       timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE catalogo.fontes_registro ADD COLUMN IF NOT EXISTS verificavel boolean NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS catalogo.fontes_registro_tabelas (
    fonte   text NOT NULL REFERENCES catalogo.fontes_registro (id) ON DELETE CASCADE,
    tabela  text NOT NULL,
    PRIMARY KEY (fonte, tabela)
);
CREATE INDEX IF NOT EXISTS idx_fontes_registro_tabelas_tabela ON catalogo.fontes_registro_tabelas (tabela);

CREATE TABLE IF NOT EXISTS catalogo.fontes_config (
    fonte            text PRIMARY KEY REFERENCES catalogo.fontes_registro (id) ON DELETE CASCADE,
    ativa            boolean NOT NULL DEFAULT false,
    na_agenda        boolean NOT NULL DEFAULT false,
    frequencia_dias  integer NOT NULL DEFAULT 14 CHECK (frequencia_dias > 0),
    alterada_em      timestamptz NOT NULL DEFAULT now(),
    alterada_por     text,
    CHECK (NOT na_agenda OR ativa)
);

-- Estado de cada fonte, calculado a partir do que o banco já registra (cargas, versões, tentativas). Não consulta a fonte na origem.
CREATE OR REPLACE VIEW catalogo.v_estado_fontes AS
WITH base AS (
    SELECT r.*, c.ativa, c.na_agenda, c.frequencia_dias,
           COALESCE((SELECT array_agg(t.tabela ORDER BY t.tabela)
                       FROM catalogo.fontes_registro_tabelas t WHERE t.fonte = r.id), '{}'::text[]) AS tabelas
      FROM catalogo.fontes_registro r
      JOIN catalogo.fontes_config c ON c.fonte = r.id
), carga AS (
    SELECT b.id, max(k.finalizada_em) AS ultima_carga_em
      FROM base b
      LEFT JOIN catalogo.cargas k
        ON k.status = 'ok' AND (k.dataset = ANY (b.tabelas) OR k.pipeline = ANY (b.pipelines))
     GROUP BY b.id
), mudanca AS (
    SELECT b.id, max(v.criada_em) AS ultimo_dado_novo_em
      FROM base b
      LEFT JOIN catalogo.versoes_fonte v ON v.dataset = ANY (b.tabelas)
     GROUP BY b.id
), linhas AS (
    SELECT b.id, sum(u.linhas_vigentes) AS linhas_vigentes
      FROM base b
      LEFT JOIN LATERAL (
            SELECT DISTINCT ON (v.dataset) v.linhas_vigentes
              FROM catalogo.versoes_fonte v
             WHERE v.dataset = ANY (b.tabelas)
             ORDER BY v.dataset, v.versao DESC) u ON true
     GROUP BY b.id
), tentativa AS (
    SELECT DISTINCT ON (b.id) b.id, t.iniciada_em, t.status, t.motivo
      FROM base b
      JOIN catalogo.tentativas_fonte t ON t.dataset = ANY (b.tabelas)
     ORDER BY b.id, t.iniciada_em DESC
), ponto AS (
    SELECT b.id,
           -- pelo catálogo do PostgreSQL, sem to_regclass: ele exigiria USAGE em cada schema de quem consulta a view (o grupo administradores não tem)
           EXISTS (SELECT 1 FROM unnest(b.tabelas) tb
                     JOIN pg_namespace n ON n.nspname = split_part(tb, '.', 1)
                     JOIN pg_class p ON p.relnamespace = n.oid AND p.relname = split_part(tb, '.', 2)
                    WHERE p.reltuples > 0) AS tem_dado
      FROM base b
), junto AS (
    SELECT b.*, k.ultima_carga_em, m.ultimo_dado_novo_em, l.linhas_vigentes,
           t.iniciada_em AS ultima_tentativa_em, t.status AS ultima_tentativa_status, t.motivo AS ultima_tentativa_motivo,
           (p.tem_dado OR k.ultima_carga_em IS NOT NULL) AS tem_dado,
           GREATEST(t.iniciada_em, k.ultima_carga_em) AS ultima_verificacao_em
      FROM base b
      JOIN carga k USING (id)
      JOIN mudanca m USING (id)
      JOIN linhas l USING (id)
      JOIN ponto p USING (id)
      LEFT JOIN tentativa t USING (id)
)
SELECT j.id AS fonte, j.nome, j.orgao, j.grupo, j.tipo_dado, j.modo_de_carga,
       j.ativa, j.na_agenda, j.frequencia_dias,
       j.tem_dado, j.linhas_vigentes,
       j.ultima_carga_em, j.ultimo_dado_novo_em,
       j.ultima_tentativa_em, j.ultima_tentativa_status, j.ultima_tentativa_motivo,
       (now()::date - j.ultima_carga_em::date)       AS dias_desde_ultima_carga,
       (now()::date - j.ultima_verificacao_em::date) AS dias_desde_ultima_verificacao,
       CASE
           WHEN j.tipo_dado = 'raster'                                         THEN 'raster_em_disco'
           WHEN j.modo_de_carga = 'bloqueada'                                  THEN 'bloqueada'
           WHEN NOT j.tem_dado AND NOT j.ativa                                 THEN 'nao_instalada'
           WHEN NOT j.tem_dado                                                 THEN 'ativada_sem_dado'
           WHEN NOT j.ativa                                                    THEN 'desativada'
           WHEN j.ultima_tentativa_status = 'falhou'                           THEN 'falhou'
           WHEN j.na_agenda AND (j.ultima_verificacao_em IS NULL
                 OR now() - j.ultima_verificacao_em > make_interval(days => 2 * j.frequencia_dias)) THEN 'atrasada'
           WHEN j.na_agenda                                                    THEN 'em_dia'
           ELSE 'sem_agenda'
       END AS situacao,
       j.tabelas, j.aviso
  FROM junto j;

GRANT SELECT ON catalogo.fontes_registro, catalogo.fontes_registro_tabelas, catalogo.fontes_config, catalogo.v_estado_fontes
      TO etl, leitura, geoserver, equipe;
