"""Areas com embargo do IDAF (Espirito Santo, WFS aberto da IDE do ES) -> vetorial.idaf_es_areas_embargadas, como ESPELHO VERSIONADO.

Da camada geonode:idaf_gelcof_fiscalizacao_area (areas fiscalizadas pelo IDAF) entra SO o recorte de embargo (n_iuf_embg preenchido). A camada nao traz autuado nem documento e nao diz a
situacao do embargo: o uso e o cruzamento por poligono (decisao de 2026-12-01). Mesma mecanica das outras fontes vivas (regras em dwlib/espelho.py): poligono novo entra; alterado fecha a versao
antiga e insere a nova; o que a camada deixou de publicar tem a versao fechada (nada e apagado; nao prova desembargo); o que sumiu e voltou identico tem a versao reaberta.

ANTES de baixar, le o estado da fonte (impressao: numero de poligonos + md5 dos atributos, sem geometria) e o do banco; se forem iguais, NAO baixa nada (dwlib/impressao.py).

Uso (a partir da raiz do repositorio):
  .\\infra\\scripts\\dw.ps1 etl fontes/idaf_es/areas_embargadas/scripts/areas_embargadas.py [opcoes]

  OPCOES: --verificar (so mostra o total da camada x o do banco) | --simular | --sem-bruto | --aceitar-queda | --fase coletar|carregar (coletar: baixa e guarda o bruto, sem tocar no banco; carregar: le o bruto e grava, so se ele for mais novo que a ultima carga ok; sem --fase faz as duas) | --forcar | --destino SCHEMA.TABELA
"""
import argparse
import hashlib
import json
import re
import sys
import time
from datetime import date
from pathlib import Path

import yaml

from dwlib import bruto, db, espelho, http, impressao
from dwlib.catalogo import Carga, registrar_dataset
from dwlib.sinais import tratar_sigterm

RAIZ = Path(__file__).resolve().parents[1]               # fontes/idaf_es/areas_embargadas
CFG = yaml.safe_load((RAIZ / "config.yaml").read_text(encoding="utf-8"))
SRID = CFG["srid_gravado"]
# coluna do banco <- campo da camada (texto, salvo o que estiver em TIPOS)
MAPA = {"projeto": "projeto", "codigo": "codigo", "area_m2": "area_m2", "num_fisc": "num_fisc", "classific": "classific", "tp_infrac": "tp_infrac", "item": "item",
        "subitem": "subitem", "data_vistoria": "dt_vistor", "municipio": "municipio", "n_iuf_mlt": "n_iuf_mlt", "data_iuf": "iuf_data", "n_iuf_embg": "n_iuf_embg",
        "n_iuf_opn": "n_iuf_opn", "n_iuf_aprs": "n_iuf_aprs", "num_proj": "num_proj", "num_ai": "num_ai", "num_tei": "num_tei", "num_tad": "num_tad",
        "data_conclusao": "dt_concl", "processo": "processo", "sep_edocs": "sep_edocs", "classif_1": "classif_1"}
CAMPOS = ["chave_linha", "fid_camada"] + list(MAPA) + ["uf", "id_estado"]
TIPOS = {"fid_camada": "bigint", "projeto": "bigint", "area_m2": "double precision", "num_fisc": "bigint", "data_vistoria": "date", "data_iuf": "date",
         "n_iuf_opn": "bigint", "n_iuf_aprs": "bigint", "num_proj": "bigint", "data_conclusao": "date", "id_estado": "smallint"}
COMPARAR = [c for c in CAMPOS if c not in ("chave_linha", "fid_camada")] + ["geom_anomala", "geom_origem_texto"]
CAMPOS_IMPRESSAO = ["fid", "processo", "n_iuf_embg", "codigo", "num_fisc", "dt_vistor", "iuf_data", "municipio", "tp_infrac", "item", "subitem", "classific",
                    "num_ai", "num_tei", "num_tad", "dt_concl", "n_iuf_mlt"]


def log(*a):
    print(*a, flush=True)


def texto(v):
    if v is None:
        return None
    v = str(v).strip()
    return None if v in ("", "None", "null", "nan") else v


def data_br(v):
    v = texto(v)
    if not v:
        return None
    for padrao, ordem in ((r"(\d{2})/(\d{2})/(\d{4})", (3, 2, 1)), (r"(\d{4})-(\d{2})-(\d{2})", (1, 2, 3))):
        m = re.match(padrao, v)
        if m:
            try:
                return date(int(m.group(ordem[0])), int(m.group(ordem[1])), int(m.group(ordem[2])))
            except ValueError:
                return None
    return None


def numero(v, tipo):
    v = texto(v)
    if v is None:
        return None
    try:
        return int(float(v)) if tipo == "int" else float(v)
    except ValueError:
        return None


def baixar(sessao):
    """Recorte de embargo da camada, em paginas ordenadas por fid; devolve (features, total anunciado)."""
    base = {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": CFG["camada"], "outputFormat": "application/json",
            "srsName": f"EPSG:{SRID}", "CQL_FILTER": CFG["filtro"]}
    h = sessao.get(CFG["url_wfs"], params={**base, "resultType": "hits"}, timeout=300)
    h.raise_for_status()
    m = re.search(r'numberMatched="(\d+)"', h.text)
    if not m:
        raise RuntimeError("resposta sem numberMatched")
    anunciado = int(m.group(1))
    feats, inicio = [], 0
    while True:
        r = sessao.get(CFG["url_wfs"], params={**base, "sortBy": "fid", "count": CFG["pagina"], "startIndex": inicio}, timeout=900)
        r.raise_for_status()
        lote = r.json()["features"]
        feats += lote
        log(f"  baixadas {len(feats)} de {anunciado}")
        if len(lote) < CFG["pagina"]:
            break
        inicio += CFG["pagina"]
    return feats, anunciado


def montar(feats):
    registros = []
    for f in feats:
        p = f["properties"]
        faltam = [c for c in CFG["campos_esperados"] if c != "fid" and c not in p]
        if faltam:
            raise RuntimeError(f"a camada nao tem os campos {faltam} (o IDAF mudou o esquema?): NADA gravado")
        reg = {c: None for c in CAMPOS}
        fid = p.get("fid")
        reg["fid_camada"] = int(fid) if fid is not None else (int(str(f.get("id", "")).rsplit(".", 1)[-1]) if str(f.get("id", "")).rsplit(".", 1)[-1].isdigit() else None)
        for col, campo in MAPA.items():
            v = p.get(campo)
            if col in ("data_vistoria", "data_iuf", "data_conclusao"):
                reg[col] = data_br(v)
            elif TIPOS.get(col) in ("bigint",):
                reg[col] = numero(v, "int")
            elif TIPOS.get(col) == "double precision":
                reg[col] = numero(v, "float")
            else:
                reg[col] = texto(v)
        reg["uf"] = CFG["uf"]
        g = f.get("geometry")
        gj = json.dumps(g, sort_keys=True) if g else None
        reg["_base"] = "|".join([reg["processo"] or "", reg["n_iuf_embg"] or "", reg["codigo"] or "", hashlib.md5((gj or "").encode()).hexdigest()])
        registros.append((reg, gj))
    grupos, repetidas = {}, 0
    for reg, _ in registros:
        grupos.setdefault(reg["_base"], []).append(reg)
    for base, regs in grupos.items():
        regs.sort(key=lambda r: r["fid_camada"] or 0)
        for k, reg in enumerate(regs):
            reg["chave_linha"] = base if k == 0 else f"{base}#{k + 1}"
        repetidas += len(regs) - 1
    return registros, repetidas


def _guardar(feats, anunciado, imp):
    return bruto.salvar_jsonl_gz(RAIZ / "bruto" / "wfs", "areas_embargadas_idaf", feats,
                                 fonte=f"{CFG['url_wfs']}?typeNames={CFG['camada']}&outputFormat=application/json&CQL_FILTER={CFG['filtro']}",
                                 filtro="recorte de embargo, uma feicao GeoJSON por linha", extra={"anunciado": anunciado, "imp": imp})


def main():
    tratar_sigterm()
    ap = argparse.ArgumentParser(description="Areas com embargo do IDAF (ES, WFS aberto) -> espelho versionado de vetorial.idaf_es_areas_embargadas")
    ap.add_argument("--verificar", action="store_true")
    ap.add_argument("--simular", action="store_true")
    ap.add_argument("--sem-bruto", action="store_true")
    ap.add_argument("--fase", choices=["coletar", "carregar"], help="coletar: baixa e guarda o bruto, sem tocar no banco | carregar: le o bruto e grava no banco (sem baixar); sem --fase faz as duas")
    ap.add_argument("--aceitar-queda", action="store_true")
    ap.add_argument("--forcar", action="store_true", help="baixa e reconcilia mesmo que a fonte seja igual ao banco")
    ap.add_argument("--destino", default=CFG["destino_padrao"], help="schema.tabela (precisa existir)")
    args = ap.parse_args()
    if not re.fullmatch(r"[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*", args.destino):
        raise SystemExit("--destino deve ser schema.tabela em minusculas")
    T, t0 = args.destino, time.time()
    if args.fase == "coletar" and args.sem_bruto:
        raise SystemExit("--fase coletar existe para guardar o bruto: nao combina com --sem-bruto")
    if args.fase == "carregar":
        conn = db.conectar()
        feats, man = bruto.ler_jsonl_gz(RAIZ / "bruto" / "wfs", "areas_embargadas_idaf")
        ja, motivo = bruto.ja_carregado(conn, "idaf_es_areas_embargadas", man)
        log(f"== IDAF-ES: bruto de {man['coletado_em']} ({len(feats)} poligonos): {motivo}")
        if ja and not args.forcar:
            return 0
        anunciado, imp = bruto.campos(man, "anunciado", "imp")
    else:
        sessao = http.sessao()
        conn = db.conectar()

        imp_n, imp_md5 = impressao.impressao(sessao, CFG["url_wfs"], CFG["camada"], CAMPOS_IMPRESSAO, "fid", cql=CFG["filtro"], pagina=CFG["pagina"])
        imp = impressao.texto(imp_n, imp_md5)
        pular, motivo = impressao.decidir(conn, T, "todos", imp, CFG["reverificar_dias"], args.forcar)
        log(f"== IDAF-ES: leitura do estado da fonte ({imp_n:,} poligonos com embargo, impressao {imp_md5[:10]}): {motivo}".replace(",", "."))
        if args.verificar:
            return 0
        if pular:
            log("nada a fazer: a fonte esta igual ao banco; nada foi baixado.")
            return 0

        feats, anunciado = baixar(sessao)
        log(f"== IDAF-ES: {len(feats):,} poligonos baixados ({anunciado:,} anunciados) em {time.time() - t0:.0f} s".replace(",", "."))
        if len(feats) != anunciado:
            raise RuntimeError(f"coleta incompleta: {len(feats)} baixados de {anunciado} anunciados: NADA gravado")
        if len(feats) < CFG["linhas_minimas"]:
            raise RuntimeError(f"so {len(feats)} poligonos (esperado mais de {CFG['linhas_minimas']}): NADA gravado")
        if args.fase == "coletar":
            destino, n = _guardar(feats, anunciado, imp)
            log(f"  bruto {destino.name}: {n} feicoes. Coleta guardada; o banco NAO foi tocado (falta a fase carregar).")
            return 0

    registros, repetidas = montar(feats)
    log(f"  chaves repetidas (ordinal): {repetidas}")

    fonte = db.id_fonte(conn, CFG["fonte"])
    with Carga(conn, "idaf_es_areas_embargadas", dataset=T, parametros=vars(args), simular=args.simular) as carga:
        cur = conn.cursor()
        cols = ", ".join(f"{c} {TIPOS.get(c, 'text')}" for c in CAMPOS)
        cur.execute(f"CREATE TEMP TABLE _stage ({cols}, geom_json text, geom geometry, geom_anomala boolean DEFAULT false, geom_origem_texto text) ON COMMIT DROP")
        with cur.copy(f"COPY _stage ({', '.join(CAMPOS)}, geom_json) FROM STDIN") as copia:
            for reg, gj in registros:
                copia.write_row([reg[c] for c in CAMPOS] + [gj])
        carga.lidas += len(registros)
        cur.execute(f"UPDATE _stage SET geom = ST_SetSRID(ST_GeomFromGeoJSON(geom_json), {SRID}) WHERE geom_json IS NOT NULL")
        cx = CFG["caixa_es"]
        caixa = f"ST_MakeEnvelope({cx['lon_min']}, {cx['lat_min']}, {cx['lon_max']}, {cx['lat_max']}, {SRID})"
        cur.execute(f"UPDATE _stage SET geom_anomala = true, geom_origem_texto = CASE WHEN geom IS NULL THEN NULL ELSE ST_AsEWKT(geom) END, "
                    f"geom = NULL WHERE geom IS NULL OR NOT (geom @ {caixa})")
        anomalas = cur.rowcount
        if anomalas:
            carga.avisos.append(f"{anomalas} poligono(s) fora do Espirito Santo ou sem geometria (geom NULL e texto original)")
        cur.execute(f"ALTER TABLE _stage ALTER COLUMN geom TYPE geometry(MultiPolygon, {SRID}) USING ST_Multi(ST_CollectionExtract(ST_Force2D(geom), 3))")
        cur.execute("SELECT count(*) FILTER (WHERE geom IS NOT NULL AND NOT ST_IsValid(geom)) FROM _stage")
        inval = cur.fetchone()[0]
        if inval:
            carga.avisos.append(f"{inval} poligono(s) invalido(s) pelo PostGIS (gravados como vieram)")
        cur.execute("UPDATE _stage s SET id_estado = e.id_estado FROM dim.estados e WHERE e.sigla_uf = s.uf")
        cur.execute("CREATE UNIQUE INDEX ON _stage (chave_linha)")
        cur.execute("ANALYZE _stage")
        log(f"  poligonos invalidos: {inval} | anomalos (fora do ES ou sem geometria): {anomalas}")
        stats = espelho.reconciliar(conn, T, ["chave_linha"], COMPARAR, CAMPOS, fonte=fonte, id_carga=carga.id, max_queda=CFG["max_queda"],
                                    aceitar_queda=args.aceitar_queda, simular=args.simular, log=log)
        if args.simular:
            conn.rollback()
            log("SIMULACAO: nada foi gravado.")
            return 0
        cur.execute("INSERT INTO catalogo.coletas (dataset, recorte, fonte, url, metodo, total_anunciado, linhas_lidas, novos, versoes_novas, fechados, "
                    "inalterados, id_carga, observacao, reabertos, edicao) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (T, "todos", "IDAF-ES (IDE do ES, WFS aberto)", CFG["url_wfs"], f"recorte de embargo ({CFG['filtro']}) da camada {CFG['camada']} em GeoJSON, paginas de {CFG['pagina']}",
                     anunciado, stats["lidos"], stats["novos"], stats["alterados"], stats["ausentes"], stats["inalterados"], carga.id,
                     f"sem autuado nem situacao; {inval} invalidos; {anomalas} anomalos; {repetidas} chaves repetidas (ordinal)", stats["reabertos"], imp))
        registrar_dataset(conn, "IDAF-ES - Areas com embargo", T, fonte, ano_referencia=date.today().year, licenca=CFG["licenca"], tipo="vetor",
                          observacoes="Recorte de embargo (n_iuf_embg) da camada geonode:idaf_gelcof_fiscalizacao_area da IDE do ES (WFS aberto). Camada estadual: so vale para imoveis do ES. "
                                      "Sem autuado nem situacao do embargo: cruzamento por poligono. Ver fontes/idaf_es/areas_embargadas/LEIAME_areas_embargadas.md.")
        conn.commit()
        carga.inseridas += stats["inseridos"]
        carga.atualizadas += stats["ausentes"]
        if args.fase is None and not args.sem_bruto:
            salvo = bruto.tentar_salvar(carga, _guardar, feats, anunciado, imp)
            if salvo:
                log(f"  bruto {salvo[0].name}: {salvo[1]} feicoes")
        log(f"== fim em {time.time() - t0:.0f} s: GRAVADO ({stats['inseridos']:,} versoes inseridas, {stats['reabertos']:,} reabertas, "
            f"{stats['ausentes']:,} fechadas por ausencia)".replace(",", "."))
        return 0


if __name__ == "__main__":
    sys.exit(main())
