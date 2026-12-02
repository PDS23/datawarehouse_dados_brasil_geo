-- Versao PUBLICADA PELA PROPRIA FONTE (edicao, data de publicacao ou de atualizacao do orgao), distinta da data em que coletamos. Idempotente.
-- Rodar como postgres:  .\infra\scripts\dw.ps1 psql -Arquivo infra\postgres\versao_na_fonte.sql
--
-- Pedido da legalidade (2026-12-02): o relatorio mostra, por fonte, a versao que o orgao publica, nao a data da coleta.
--   catalogo.coletas.versao_na_fonte / versao_na_fonte_tipo   (o pipeline pode gravar direto; ex.: MTE)
--   catalogo.versoes_fonte.versao_na_fonte / _tipo            (a versao da fonte guarda o valor da carga que a criou)
--   catalogo.anexo_fontes(versao) devolve as duas colunas
-- Quando o pipeline nao grava, catalogo.derivar_versao_na_fonte(dataset, edicao) deriva: da edicao ja guardada (PRODES, CNUC, CNFP, IBGE, ANA, MMA) ou dos dados
-- (FUNAI: maior data_atualizacao; IBAMA: ultima_atualizacao_relatorio do arquivo). Fonte que nao publica versao recebe o marcador explicito 'nao_publicada' e valor NULL:
-- nunca se inventa versao.
--
-- versao_na_fonte_tipo: edicao | data_catalogo | data_atualizacao | data_atualizacao_pagina | nao_publicada (NULL = ainda nao avaliada)

ALTER TABLE catalogo.coletas       ADD COLUMN IF NOT EXISTS versao_na_fonte text;
ALTER TABLE catalogo.coletas       ADD COLUMN IF NOT EXISTS versao_na_fonte_tipo text;
ALTER TABLE catalogo.versoes_fonte ADD COLUMN IF NOT EXISTS versao_na_fonte text;
ALTER TABLE catalogo.versoes_fonte ADD COLUMN IF NOT EXISTS versao_na_fonte_tipo text;
COMMENT ON COLUMN catalogo.coletas.versao_na_fonte IS 'Versao publicada pela propria fonte (edicao, data de publicacao ou de atualizacao do orgao), nao a data da coleta. NULL quando a fonte nao publica (ver versao_na_fonte_tipo).';
COMMENT ON COLUMN catalogo.coletas.versao_na_fonte_tipo IS 'O que versao_na_fonte significa: edicao, data_catalogo (data do catalogo do TerraBrasilis), data_atualizacao (data de atualizacao informada pelo orgao ou no arquivo), data_atualizacao_pagina (data de atualizacao da pagina do orgao) ou nao_publicada (a fonte nao publica versao).';
COMMENT ON COLUMN catalogo.versoes_fonte.versao_na_fonte IS 'Versao publicada pela propria fonte na carga que criou esta versao (ver catalogo.coletas.versao_na_fonte).';
COMMENT ON COLUMN catalogo.versoes_fonte.versao_na_fonte_tipo IS 'O que versao_na_fonte significa (ver catalogo.coletas.versao_na_fonte_tipo).';

CREATE OR REPLACE FUNCTION catalogo.derivar_versao_na_fonte(p_dataset text, p_edicao text, OUT valor text, OUT tipo text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = catalogo, pg_catalog AS $$
DECLARE
    camada text; ano text;
BEGIN
    valor := NULL; tipo := NULL;
    CASE
        WHEN p_dataset = 'vetorial.prodes_desmatamento' AND p_edicao ~ '^[0-9]{8}$' THEN
            valor := to_char(to_date(p_edicao, 'YYYYMMDD'), 'YYYY-MM-DD'); tipo := 'data_catalogo';
            BEGIN
                EXECUTE 'SELECT max(year)::text FROM vetorial.prodes_desmatamento WHERE vigente_ate IS NULL' INTO ano;
                IF ano IS NOT NULL THEN valor := valor || ' (mapeamento PRODES ' || ano || ')'; END IF;
            EXCEPTION WHEN OTHERS THEN NULL; END;
        WHEN p_dataset = 'vetorial.prodes_marco_ue' AND p_edicao ~ '^[0-9]{8}$' THEN
            valor := to_char(to_date(p_edicao, 'YYYYMMDD'), 'YYYY-MM-DD'); tipo := 'data_catalogo';
        WHEN p_dataset IN ('vetorial.mma_unidades_conservacao', 'vetorial.sfb_florestas_publicas', 'vetorial.mma_areas_prioritarias', 'vetorial.ibge_geologia',
                           'vetorial.ibge_geomorfologia', 'vetorial.ibge_pedologia', 'vetorial.ibge_vegetacao', 'vetorial.ana_bho_trechos_drenagem',
                           'vetorial.ana_bho_cursos_dagua', 'vetorial.ana_bho_linha_costa', 'vetorial.ana_bho_bacias_otto') AND p_edicao IS NOT NULL THEN
            valor := p_edicao; tipo := 'edicao';
        WHEN p_dataset = 'vetorial.ibge_territorios_quilombolas' AND p_edicao IS NOT NULL THEN
            camada := substring(p_edicao from '(qg_[0-9]{4}_[^:]*)$');
            IF camada IS NOT NULL THEN
                valor := substring(camada from 'qg_([0-9]{4})') || ' (' || camada || ')'; tipo := 'edicao';
            END IF;
        WHEN p_dataset = 'vetorial.funai_terras_indigenas' THEN
            EXECUTE 'SELECT max(data_atualizacao)::text FROM vetorial.funai_terras_indigenas WHERE vigente_ate IS NULL' INTO valor; tipo := 'data_atualizacao';
        WHEN p_dataset IN ('vetorial.ibama_embargos', 'vetorial.ibama_autos_infracao') THEN
            EXECUTE format('SELECT to_char(max(ultima_atualizacao_relatorio), ''YYYY-MM-DD HH24:MI'') FROM %s WHERE vigente_ate IS NULL', p_dataset) INTO valor; tipo := 'data_atualizacao';
        WHEN p_dataset IN ('vetorial.sicar_imoveis', 'vetorial.icmbio_areas_embargadas', 'vetorial.icmbio_autos_infracao', 'vetorial.sisema_mg_areas_embargadas',
                           'vetorial.idaf_es_areas_embargadas', 'vetorial.sema_mt_areas_embargadas', 'vetorial.sema_mt_areas_desembargadas',
                           'vetorial.deter_alertas', 'vetorial.mapbiomas_alerta') THEN
            tipo := 'nao_publicada';
        ELSE NULL;
    END CASE;
END $$;
COMMENT ON FUNCTION catalogo.derivar_versao_na_fonte(text, text) IS 'Deriva a versao publicada pela fonte a partir da edicao guardada e dos dados vigentes. Fonte sem versao: tipo nao_publicada e valor NULL (nunca se inventa).';

-- Gatilho da carga: grava a versao da fonte tambem com a versao publicada pelo orgao ----------------------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION catalogo.trg_carga_versao() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = catalogo, pg_catalog AS $$
DECLARE
    mudou boolean; v integer; n bigint; c record; vv text; vt text;
BEGIN
    IF NEW.dataset IS NULL OR NEW.pipeline = 'limpeza_versoes' OR NEW.dataset LIKE '%\_teste%' OR NEW.dataset LIKE '%teste.%' OR NEW.dataset LIKE '%,%' THEN
        RETURN NEW;
    END IF;
    IF NEW.status NOT IN ('ok', 'falhou') OR NEW.status IS NOT DISTINCT FROM OLD.status THEN
        RETURN NEW;
    END IF;
    SELECT COALESCE(sum(COALESCE(novos,0)), 0) novos, COALESCE(sum(COALESCE(versoes_novas,0)), 0) alt, COALESCE(sum(COALESCE(fechados,0)), 0) fech,
           COALESCE(sum(COALESCE(reabertos,0)), 0) reab, max(edicao) edicao, max(versao_na_fonte) vnf, max(versao_na_fonte_tipo) vnft INTO c FROM catalogo.coletas WHERE id_carga = NEW.id;
    mudou := NEW.status = 'ok' AND (COALESCE(NEW.linhas_inseridas,0) + COALESCE(NEW.linhas_atualizadas,0) > 0 OR c.novos + c.alt + c.fech + c.reab > 0);
    INSERT INTO catalogo.tentativas_fonte (dataset, pipeline, origem, iniciada_em, finalizada_em, status, motivo, id_carga)
    VALUES (NEW.dataset, NEW.pipeline, 'carga', NEW.iniciada_em, COALESCE(NEW.finalizada_em, now()),
            CASE WHEN NEW.status = 'falhou' THEN 'falhou' WHEN mudou THEN 'ok' ELSE 'sem_mudanca' END,
            CASE WHEN NEW.status = 'falhou' THEN left(NEW.mensagem, 600) END, NEW.id);
    IF mudou THEN
        SELECT COALESCE(max(versao), 0) + 1 INTO v FROM catalogo.versoes_fonte WHERE dataset = NEW.dataset;
        BEGIN                                              -- contagem de vigentes: se falhar (tabela sem vigente_ate, permissao), segue sem ela
            EXECUTE format('SELECT count(*) FROM %s WHERE vigente_ate IS NULL', NEW.dataset) INTO n;
        EXCEPTION WHEN OTHERS THEN
            BEGIN EXECUTE format('SELECT count(*) FROM %s', NEW.dataset) INTO n; EXCEPTION WHEN OTHERS THEN n := NULL; END;
        END;
        IF c.vnft IS NOT NULL OR c.vnf IS NOT NULL THEN    -- o pipeline informou a versao da fonte
            vv := c.vnf; vt := c.vnft;
        ELSE
            BEGIN SELECT d.valor, d.tipo INTO vv, vt FROM catalogo.derivar_versao_na_fonte(NEW.dataset, c.edicao) d;
            EXCEPTION WHEN OTHERS THEN vv := NULL; vt := NULL; END;
        END IF;
        INSERT INTO catalogo.versoes_fonte (dataset, versao, id_carga, edicao, novos, versoes_novas, fechados, reabertos, linhas_vigentes, versao_na_fonte, versao_na_fonte_tipo)
        VALUES (NEW.dataset, v, NEW.id, c.edicao, c.novos, c.alt, c.fech, c.reab, n, vv, vt)
        ON CONFLICT (dataset, id_carga) DO NOTHING;
    END IF;
    RETURN NEW;
END $$;

-- Anexo do relatorio: agora com a versao publicada pela fonte --------------------------------------------------------------------------------------------------------------------
DROP FUNCTION IF EXISTS catalogo.anexo_fontes(integer);
CREATE FUNCTION catalogo.anexo_fontes(p_versao integer DEFAULT NULL)
RETURNS TABLE (orgao text, fonte text, dataset text, url text, metodo text, coletado_em timestamptz, edicao text, registros bigint, versao_fonte integer,
               versao_na_fonte text, versao_na_fonte_tipo text, ultima_tentativa_em timestamptz, ultima_tentativa_status text, ultima_tentativa_motivo text)
LANGUAGE sql STABLE AS $$
    WITH vb AS (
        SELECT b.fontes FROM catalogo.versoes_banco b WHERE b.versao = COALESCE(p_versao, (SELECT max(versao) FROM catalogo.versoes_banco))
    ), f AS (
        SELECT k AS dataset, (vb.fontes ->> k)::integer AS versao FROM vb, jsonb_object_keys(vb.fontes) k
    )
    SELECT fo.nome, COALESCE(d.nome, f.dataset), f.dataset,
           COALESCE(co.url, fo.url), co.metodo, COALESCE(co.coletado_em, vf.criada_em), COALESCE(vf.edicao, co.edicao), vf.linhas_vigentes, f.versao,
           vf.versao_na_fonte, vf.versao_na_fonte_tipo,
           t.iniciada_em, t.status, t.motivo
    FROM f
    JOIN catalogo.versoes_fonte vf ON vf.dataset = f.dataset AND vf.versao = f.versao
    LEFT JOIN catalogo.datasets d ON d.schema_tabela = f.dataset
    LEFT JOIN dim.fontes fo ON fo.id_fonte = d.id_fonte
    LEFT JOIN LATERAL (SELECT c.url, c.metodo, c.coletado_em, c.edicao FROM catalogo.coletas c WHERE c.id_carga = vf.id_carga ORDER BY c.id DESC LIMIT 1) co ON true
    LEFT JOIN LATERAL (SELECT t2.iniciada_em, t2.status, t2.motivo FROM catalogo.tentativas_fonte t2 WHERE t2.dataset = f.dataset ORDER BY t2.iniciada_em DESC LIMIT 1) t ON true
    ORDER BY fo.nome, f.dataset
$$;
GRANT EXECUTE ON FUNCTION catalogo.anexo_fontes(integer), catalogo.derivar_versao_na_fonte(text, text) TO etl, leitura, analistas;

-- Preenchimento do que ja existe ---------------------------------------------------------------------------------------------------------------------------------------------------
-- edicao e marcadores valem para toda versao; o que vem dos DADOS (FUNAI, IBAMA) so se sabe hoje para a versao mais recente (as antigas ficam NULL: sem inventar)
DO $$
DECLARE r record; d record;
BEGIN
    FOR r IN SELECT vf.id, vf.dataset, vf.edicao, vf.versao = (SELECT max(v2.versao) FROM catalogo.versoes_fonte v2 WHERE v2.dataset = vf.dataset) AS mais_recente
             FROM catalogo.versoes_fonte vf WHERE vf.versao_na_fonte_tipo IS NULL LOOP
        IF r.dataset IN ('vetorial.funai_terras_indigenas', 'vetorial.ibama_embargos', 'vetorial.ibama_autos_infracao') AND NOT r.mais_recente THEN
            CONTINUE;
        END IF;
        SELECT * INTO d FROM catalogo.derivar_versao_na_fonte(r.dataset, r.edicao);
        IF d.tipo IS NOT NULL THEN
            UPDATE catalogo.versoes_fonte SET versao_na_fonte = d.valor, versao_na_fonte_tipo = d.tipo WHERE id = r.id;
        END IF;
    END LOOP;
END $$;

SELECT dataset, versao_na_fonte_tipo, versao_na_fonte FROM catalogo.versoes_fonte vf
WHERE versao = (SELECT max(v2.versao) FROM catalogo.versoes_fonte v2 WHERE v2.dataset = vf.dataset) ORDER BY dataset;
