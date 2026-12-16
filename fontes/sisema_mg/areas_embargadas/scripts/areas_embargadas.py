"""Areas embargadas pelo Sisema (Minas Gerais, WFS aberto da IDE-Sisema) -> vetorial.sisema_mg_areas_embargadas, como ESPELHO VERSIONADO.

Baixa a camada inteira em paginas (GeoJSON, sortBy=id) e reconcilia com o banco igual as outras fontes vivas (regras em dwlib/espelho.py): poligono novo entra; alterado fecha a versao
antiga e insere a nova; o que a camada deixou de publicar tem a versao fechada (nada e apagado na coleta); o que sumiu e voltou identico tem a versao reaberta.
A fonte nao traz situacao nem desembargo: a versao fechada (saiu da lista) e a unica pista de desembargo.

DADO PESSOAL: o Sisema ja publica o CPF mascarado (XXX.999.999-XX) e o nome de pessoa fisica so com iniciais; nada e completado. CNPJ como vem.

Uso (a partir da raiz do repositorio):
  .\\infra\\scripts\\dw.ps1 etl fontes/sisema_mg/areas_embargadas/scripts/areas_embargadas.py [opcoes]

  OPCOES: --verificar (so mostra o total da camada x o do banco) | --simular | --sem-bruto | --aceitar-queda | --fase coletar|carregar (coletar: baixa e guarda o bruto, sem tocar no banco; carregar: le o bruto e grava, so se ele for mais novo que a ultima carga ok; sem --fase faz as duas) | --forcar | --destino SCHEMA.TABELA

ANTES de baixar, le o estado da fonte (impressao: numero de poligonos + md5 dos atributos, sem geometria) e o do banco; se forem iguais, NAO baixa nada (dwlib/impressao.py).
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

from dwlib import bruto, db, documento, espelho, http, impressao
from dwlib.catalogo import Carga, registrar_dataset
from dwlib.sinais import tratar_sigterm

RAIZ = Path(__file__).resolve().parents[1]               # fontes/sisema_mg/areas_embargadas
CFG = yaml.safe_load((RAIZ / "config.yaml").read_text(encoding="utf-8"))
SRID = CFG["srid_gravado"]
# coluna do banco <- campo da camada
MAPA = {"num_ai": "num_ai", "af_vincula": "af_vincula", "num_ato_fi": "num_ato_fi", "fiscalizado": "fiscalizad", "doc_fiscal": "doc_fiscal",
        "municipio_local": "local_fisc", "atividade": "atividade_", "embasamento": "embasament", "decreto": "decreto", "artigo": "artigo", "codigo": "codigo",
        "inciso": "inciso", "alinea": "alinea", "descricao_infracao": "descricao_", "penalidade": "penalidade", "valor_multa": "valor_mult",
        "valor_advertencia": "valor_adve", "outras_penalidades": "outras_pen"}
CAMPOS = (["chave_linha", "id_fonte_camada"] + list(MAPA) + ["tipo_doc", "cnpj", "cnpj_valido", "cpf_miolo", "data_fiscalizacao", "uf", "id_estado"])
TIPOS = {"id_fonte_camada": "bigint", "cnpj_valido": "boolean", "data_fiscalizacao": "date", "id_estado": "smallint"}
COMPARAR = [c for c in CAMPOS if c not in ("chave_linha", "id_fonte_camada")] + ["geom_anomala", "geom_origem_texto"]
# campos da leitura leve do estado da fonte (sem geometria; ver dwlib/impressao.py)
CAMPOS_IMPRESSAO = ["id", "num_ai", "af_vincula", "num_ato_fi", "fiscalizad", "doc_fiscal", "data_fisca", "local_fisc", "codigo", "inciso", "alinea", "penalidade", "valor_mult"]


def log(*a):
    print(*a, flush=True)


def texto(v):
    if v is None:
        return None
    v = str(v).strip()
    return None if v in ("", "None", "null", "nan") else v


def data_fisca(v):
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


def classificar_doc(v):
    """(tipo, cnpj, cnpj_valido, cpf_miolo) a partir do doc_fiscal como o Sisema publica."""
    v = texto(v)
    if not v:
        return "OUTRO", None, None, None
    digitos = re.sub(r"\D", "", v)
    if len(digitos) == 14 and "X" not in v.upper():
        return "CNPJ", digitos, documento.cnpj_valido(digitos), None
    m = re.fullmatch(r"[Xx*]{3}\.(\d{3})\.(\d{3})-[Xx*]{2}", v)
    if m:
        return "CPF_MASCARADO", None, None, m.group(1) + m.group(2)
    return "OUTRO", None, None, None


def baixar(sessao):
    """Camada inteira em paginas ordenadas por id; devolve (features, total anunciado)."""
    base = {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": CFG["camada"], "outputFormat": "application/json", "srsName": f"EPSG:{SRID}"}
    h = sessao.get(CFG["url_wfs"], params={**base, "resultType": "hits"}, timeout=300)
    h.raise_for_status()
    m = re.search(r'numberMatched="(\d+)"', h.text)
    if not m:
        raise RuntimeError("resposta sem numberMatched")
    anunciado = int(m.group(1))
    feats, inicio = [], 0
    while True:
        r = sessao.get(CFG["url_wfs"], params={**base, "sortBy": "id", "count": CFG["pagina"], "startIndex": inicio}, timeout=900)
        r.raise_for_status()
        lote = r.json()["features"]
        feats += lote
        log(f"  baixadas {len(feats)} de {anunciado}")
        if len(lote) < CFG["pagina"]:
            break
        inicio += CFG["pagina"]
    return feats, anunciado


def montar(feats):
    registros, cont = [], {"CNPJ": 0, "CPF_MASCARADO": 0, "OUTRO": 0}
    for f in feats:
        p = f["properties"]
        faltam = [c for c in CFG["campos_esperados"] if c != "id" and c not in p]
        if faltam:
            raise RuntimeError(f"a camada nao tem os campos {faltam} (o Sisema mudou o esquema?): NADA gravado")
        reg = {c: None for c in CAMPOS}
        reg["id_fonte_camada"] = f.get("id") if isinstance(f.get("id"), int) else p.get("id")
        for col, campo in MAPA.items():
            reg[col] = texto(p.get(campo))
        reg["tipo_doc"], reg["cnpj"], reg["cnpj_valido"], reg["cpf_miolo"] = classificar_doc(reg["doc_fiscal"])
        cont[reg["tipo_doc"]] += 1
        reg["data_fiscalizacao"] = data_fisca(p.get("data_fisca"))
        reg["uf"] = CFG["uf"]
        g = f.get("geometry")
        gj = json.dumps(g, sort_keys=True) if g else None
        reg["_base"] = "|".join([reg["num_ai"] or "", reg["af_vincula"] or "", reg["num_ato_fi"] or "", reg["codigo"] or "", reg["artigo"] or "", reg["inciso"] or "",
                                 reg["alinea"] or "", reg["doc_fiscal"] or "", hashlib.md5((gj or "").encode()).hexdigest()])
        registros.append((reg, gj))
    grupos, repetidas = {}, 0
    for reg, _ in registros:
        grupos.setdefault(reg["_base"], []).append(reg)
    for base, regs in grupos.items():
        regs.sort(key=lambda r: r["id_fonte_camada"] or 0)
        for k, reg in enumerate(regs):
            reg["chave_linha"] = base if k == 0 else f"{base}#{k + 1}"
        repetidas += len(regs) - 1
    return registros, cont, repetidas


def _guardar(feats, anunciado, imp):
    return bruto.salvar_jsonl_gz(RAIZ / "bruto" / "wfs", "areas_embargadas_sisema", feats,
                                 fonte=f"{CFG['url_wfs']}?typeNames={CFG['camada']}&outputFormat=application/json",
                                 filtro="camada inteira, uma feicao GeoJSON por linha", extra={"anunciado": anunciado, "imp": imp})


def main():
    tratar_sigterm()
    ap = argparse.ArgumentParser(description="Areas embargadas pelo Sisema (MG, WFS aberto) -> espelho versionado de vetorial.sisema_mg_areas_embargadas")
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
        feats, man = bruto.ler_jsonl_gz(RAIZ / "bruto" / "wfs", "areas_embargadas_sisema")
        ja, motivo = bruto.ja_carregado(conn, "sisema_mg_areas_embargadas", man)
        log(f"== Sisema-MG: bruto de {man['coletado_em']} ({len(feats)} poligonos): {motivo}")
        if ja and not args.forcar:
            return 0
        anunciado, imp = bruto.campos(man, "anunciado", "imp")
    else:
        sessao = http.sessao()
        conn = db.conectar()

        if args.verificar:
            h = sessao.get(CFG["url_wfs"], params={"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": CFG["camada"], "resultType": "hits"}, timeout=300)
            h.raise_for_status()
            cur = conn.cursor()
            cur.execute(f"SELECT count(*) FROM {T} WHERE vigente_ate IS NULL")
            achado = re.search(r'numberMatched="(\d+)"', h.text)
            log(f"camada do Sisema: {achado.group(1) if achado else 'resposta sem numberMatched'} poligonos | banco (vigentes): {cur.fetchone()[0]}")
            return 0

        imp_n, imp_md5 = impressao.impressao(sessao, CFG["url_wfs"], CFG["camada"], CAMPOS_IMPRESSAO, "id", pagina=CFG["pagina"])
        imp = impressao.texto(imp_n, imp_md5)
        pular, motivo = impressao.decidir(conn, T, "todos", imp, CFG["reverificar_dias"], args.forcar)
        log(f"== Sisema-MG: leitura do estado da fonte ({imp_n:,} poligonos, impressao {imp_md5[:10]}): {motivo}".replace(",", "."))
        if pular:
            log("nada a fazer: a fonte esta igual ao banco; nada foi baixado.")
            return 0
        feats, anunciado = baixar(sessao)
        log(f"== Sisema-MG: {len(feats):,} poligonos baixados ({anunciado:,} anunciados) em {time.time() - t0:.0f} s".replace(",", "."))
        if len(feats) != anunciado:
            raise RuntimeError(f"coleta incompleta: {len(feats)} baixados de {anunciado} anunciados: NADA gravado")
        if len(feats) < CFG["linhas_minimas"]:
            raise RuntimeError(f"so {len(feats)} poligonos (esperado mais de {CFG['linhas_minimas']}): NADA gravado")
        if args.fase == "coletar":
            destino, n = _guardar(feats, anunciado, imp)
            log(f"  bruto {destino.name}: {n} feicoes. Coleta guardada; o banco NAO foi tocado (falta a fase carregar).")
            return 0

    registros, cont, repetidas = montar(feats)
    log(f"  documento: CNPJ {cont['CNPJ']:,} | CPF mascarado {cont['CPF_MASCARADO']:,} | outro/vazio {cont['OUTRO']} | chaves repetidas (ordinal): {repetidas}".replace(",", "."))

    fonte = db.id_fonte(conn, CFG["fonte"])
    with Carga(conn, "sisema_mg_areas_embargadas", dataset=T, parametros=vars(args), simular=args.simular) as carga:
        cur = conn.cursor()
        cols = ", ".join(f"{c} {TIPOS.get(c, 'text')}" for c in CAMPOS)
        cur.execute(f"CREATE TEMP TABLE _stage ({cols}, geom_json text, geom geometry, geom_anomala boolean DEFAULT false, geom_origem_texto text) ON COMMIT DROP")
        with cur.copy(f"COPY _stage ({', '.join(CAMPOS)}, geom_json) FROM STDIN") as copia:
            for reg, gj in registros:
                copia.write_row([reg[c] for c in CAMPOS] + [gj])
        carga.lidas += len(registros)
        cur.execute(f"UPDATE _stage SET geom = ST_SetSRID(ST_GeomFromGeoJSON(geom_json), {SRID}) WHERE geom_json IS NOT NULL")
        cx = CFG["caixa_mg"]
        caixa = f"ST_MakeEnvelope({cx['lon_min']}, {cx['lat_min']}, {cx['lon_max']}, {cx['lat_max']}, {SRID})"
        cur.execute(f"UPDATE _stage SET geom_anomala = true, geom_origem_texto = CASE WHEN geom IS NULL THEN NULL ELSE ST_AsEWKT(geom) END, "
                    f"geom = NULL WHERE geom IS NULL OR NOT (geom @ {caixa})")
        anomalas = cur.rowcount
        if anomalas:
            carga.avisos.append(f"{anomalas} poligono(s) fora de Minas Gerais ou sem geometria (geom NULL e texto original)")
        cur.execute(f"ALTER TABLE _stage ALTER COLUMN geom TYPE geometry(MultiPolygon, {SRID}) USING ST_Multi(ST_Force2D(geom))")
        cur.execute("SELECT count(*) FILTER (WHERE geom IS NOT NULL AND NOT ST_IsValid(geom)) FROM _stage")
        inval = cur.fetchone()[0]
        if inval:
            carga.avisos.append(f"{inval} poligono(s) invalido(s) pelo PostGIS (gravados como vieram)")
        cur.execute("UPDATE _stage s SET id_estado = e.id_estado FROM dim.estados e WHERE e.sigla_uf = s.uf")
        cur.execute("CREATE UNIQUE INDEX ON _stage (chave_linha)")
        cur.execute("ANALYZE _stage")
        log(f"  poligonos invalidos: {inval} | anomalos (fora de MG ou sem geometria): {anomalas}")
        stats = espelho.reconciliar(conn, T, ["chave_linha"], COMPARAR, CAMPOS, fonte=fonte, id_carga=carga.id, max_queda=CFG["max_queda"],
                                    aceitar_queda=args.aceitar_queda, simular=args.simular, log=log)
        if args.simular:
            conn.rollback()
            log("SIMULACAO: nada foi gravado.")
            return 0
        cur.execute("INSERT INTO catalogo.coletas (dataset, recorte, fonte, url, metodo, total_anunciado, linhas_lidas, novos, versoes_novas, fechados, "
                    "inalterados, id_carga, observacao, reabertos, edicao) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (T, "todos", "Sisema-MG (IDE-Sisema, WFS aberto)", CFG["url_wfs"], f"camada inteira {CFG['camada']} em GeoJSON, paginas de {CFG['pagina']}",
                     anunciado, stats["lidos"], stats["novos"], stats["alterados"], stats["ausentes"], stats["inalterados"], carga.id,
                     f"CPF so mascarado como a fonte publica; {inval} invalidos; {anomalas} anomalos; {repetidas} chaves repetidas (ordinal)", stats["reabertos"], imp))
        registrar_dataset(conn, "Sisema-MG - Areas embargadas", T, fonte, ano_referencia=date.today().year, licenca=CFG["licenca"], tipo="vetor",
                          observacoes="Camada IDE:ide_2304_mg_areas_embargadas_sisema_pol da IDE-Sisema (WFS aberto). Camada estadual: so vale para imoveis de MG. "
                                      "Sem situacao/desembargo na fonte. Ver fontes/sisema_mg/areas_embargadas/LEIAME_areas_embargadas.md.")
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
