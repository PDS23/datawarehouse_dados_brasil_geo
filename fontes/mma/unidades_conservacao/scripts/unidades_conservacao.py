"""Unidades de conservação do CNUC (Ministério do Meio Ambiente) -> vetorial.mma_unidades_conservacao, como ESPELHO VERSIONADO.

Duas origens, a mesma reconciliação (regras em dwlib/espelho.py: UC nova entra; alterada fecha a versão antiga e insere a nova; UC que a edição não traz tem a
versão fechada, nada é apagado; UC que sumiu e voltou idêntica tem a versão reaberta):

  1. AUTOMÁTICA (padrão): o WFS do MMA na INDE (geoservicos.inde.gov.br, camadas `cnuc_*`). O pipeline lê a lista de camadas, escolhe a edição mais recente (pelo título,
     "07/2026") e baixa os polígonos (3.406 na edição 2026_07). O WFS só publica POLÍGONOS: as UCs que só têm ponto esquemático (170 na edição 2026_07) NÃO estão lá. Por isso,
     neste modo, o fechamento por ausência vale só para `camada_origem = 'poligonos'`: as UCs de ponto continuam como estão até alguém entregar um zip (origem 2).
     O WFS também não traz o campo `outro_ato`: o valor vigente é mantido. As coordenadas do WFS vêm com 8 casas decimais; uma geometria que difere da vigente por menos de
     `tolerancia_vertice_graus` em todos os vértices (e com o mesmo número deles) é a mesma geometria, e a versão vigente é mantida (sem isso toda UC pareceria alterada).
  2. MANUAL (`--arquivo bruto/cnuc_AAAA_MM.zip`): o zip do CNUC, que traz polígonos E pontos. Carga manual autorizada em 2026-10-27, porque o shapefile mais recente só existe
     em links do SharePoint do MMA (com token, instáveis). É o único jeito de atualizar as UCs só com ponto. Fecha por ausência nas duas camadas, como antes.

Uso (a partir da raiz do repositório):
  .\\infra\\scripts\\dw.ps1 etl fontes/mma/unidades_conservacao/scripts/unidades_conservacao.py [opções]

  OPÇÕES: --verificar (lista as camadas do WFS e a edição do banco; não grava) | --simular | --aceitar-queda
          --camada MMA:cnuc_26_07_31 (padrão: a edição mais recente) | --arquivo bruto/cnuc_AAAA_MM.zip (usa o zip, não o WFS)
          --destino SCHEMA.TABELA (padrão: o do config.yaml; a tabela precisa existir: sql/01_tabela.sql)

A chave é cd_cnuc. O zip tem dois shapefiles com UCs DIFERENTES: polígonos (3.406 na edição 2026_07) e pontos esquemáticos das UCs sem polígono (170).
"""
import argparse
import hashlib
import re
import struct
import sys
import time
import zipfile
from decimal import Decimal
from pathlib import Path

import yaml

from dwlib import db, espelho, http, impressao, wfs
from dwlib.catalogo import Carga, registrar_dataset
from dwlib.sinais import tratar_sigterm

RAIZ = Path(__file__).resolve().parents[1]               # fontes/mma/unidades_conservacao
CFG = yaml.safe_load((RAIZ / "config.yaml").read_text(encoding="utf-8"))
SRID = CFG["srid_gravado"]

# colunas do banco (na ordem da tabela) que vêm dos shapefiles: coluna -> nome do campo no shapefile
NUMERICAS = ["ha_total", "ha_ato", "amazonia", "caatinga", "cerrado", "matlantica", "pampa", "pantanal", "marinho"]
TEXTOS_POL = ["docleg_id", "uc_id", "wdpa_pid", "nome_uc", "cria_ano", "cria_ato", "outro_ato", "pl_manejo", "co_gestor", "quali_pol", "ppgr", "esfera", "uf",
              "municipio", "org_gestor", "grupo", "categoria", "cat_iucn", "situacao", "limite"]
CAMPO_PONTO = {"nome_uc": "nome_uc", "nome_abrev": "NomeAbrev", "cria_ano": "cria_ano", "cria_ato": "cria_ato", "quali_pol": "quali_pol", "ppgr_rev": "ppgr_rev",
               "esfera": "esfera", "org_gestor": "org_gestor", "grupo": "grupo", "categoria": "categoria", "sitiopatri": "sitiopatri", "ramsar": "ramsar",
               "mosaico": "mosaico", "biosfera": "biosfera"}
CAMPOS = (["cd_cnuc", "camada_origem", "docleg_id", "uc_id", "wdpa_pid", "nome_uc", "nome_abrev", "cria_ano", "ano_criacao", "cria_ato", "outro_ato", "pl_manejo",
           "co_gestor", "quali_pol", "ppgr", "ppgr_rev", "ha_total", "ha_ato", "esfera", "uf", "municipio", "org_gestor", "grupo", "categoria", "cat_iucn"]
          + NUMERICAS[2:] + ["situacao", "limite", "sitiopatri", "ramsar", "mosaico", "biosfera", "siscosmar", "longitude_ponto", "latitude_ponto", "edicao"])
COLS_STAGE = {"ano_criacao": "smallint", "siscosmar": "integer", "longitude_ponto": "double precision", "latitude_ponto": "double precision",
              **{c: "numeric" for c in NUMERICAS}}
COMPARAR = [c for c in CAMPOS if c not in ("cd_cnuc", "edicao")] + ["geom_anomala", "geom_origem_texto"]


def log(*a):
    print(*a, flush=True)


def vazio(v):
    return v is None or (isinstance(v, float) and v != v) or str(v).strip() in ("", "nan", "None")


def texto(v):
    return None if vazio(v) else str(v).strip()


def numero(v):
    return None if vazio(v) else Decimal(str(v).strip().replace(",", "."))


def ler_shapefile(zip_path, nome):
    from pyogrio.raw import read
    meta, _, geoms, campos = read(f"/vsizip/{zip_path}/{nome}")
    campos_fonte = [str(c) for c in meta["fields"]]
    return meta, geoms, {c: campos[i] for i, c in enumerate(campos_fonte)}


def escolher_arquivo(args):
    if args.arquivo:
        p = Path(args.arquivo)
        p = p if p.is_absolute() else (RAIZ.parents[2] / p)
    else:
        achados = sorted(RAIZ.joinpath("bruto").glob("cnuc_*.zip"), key=lambda f: re.search(CFG["padrao_arquivo"], f.name).groups() if re.search(CFG["padrao_arquivo"], f.name) else ("",))
        if not achados:
            raise SystemExit("nenhum bruto/cnuc_AAAA_MM.zip: baixe o zip do CNUC (ver LEIAME_unidades_conservacao.md) e coloque em bruto/")
        p = achados[-1]
    m = re.fullmatch(CFG["padrao_arquivo"], p.name)
    if not m or not p.exists():
        raise SystemExit(f"arquivo invalido ou inexistente: {p} (esperado: cnuc_AAAA_MM.zip)")
    return p, f"{m.group(1)}_{m.group(2)}"


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def ajustar_ao_vigente(conn, T, carga):
    """So no modo WFS. (1) Campos que o WFS nao publica (campos_fora_do_wfs) mantem o valor vigente. (2) Geometria: o WFS entrega coordenadas com 8 casas
    decimais, o banco tem as do shapefile. Se a vigente e a do WFS tem o mesmo numero de vertices e nenhum vertice difere mais que tolerancia_vertice_graus,
    sao a mesma geometria e a do banco e mantida no stage (senao toda UC pareceria alterada). Mudanca de verdade (outro numero de vertices, ou desvio maior) passa."""
    cur = conn.cursor()
    for campo in CFG["wfs"]["campos_fora_do_wfs"]:
        cur.execute(f"UPDATE _stage s SET {campo} = c.{campo} FROM {T} c WHERE c.vigente_ate IS NULL AND c.cd_cnuc = s.cd_cnuc AND s.{campo} IS NULL")
    tol = float(CFG["wfs"]["tolerancia_vertice_graus"])
    cur.execute(f"""CREATE TEMP TABLE _mesma ON COMMIT DROP AS
        WITH a AS (SELECT c.cd_cnuc, (ST_DumpPoints(c.geom)).path AS p, (ST_DumpPoints(c.geom)).geom AS g
                   FROM {T} c JOIN _stage s USING (cd_cnuc)
                   WHERE c.vigente_ate IS NULL AND c.camada_origem = 'poligonos' AND c.geom IS NOT NULL AND s.geom IS NOT NULL
                     AND ST_NPoints(c.geom) = ST_NPoints(s.geom)),
             b AS (SELECT s.cd_cnuc, (ST_DumpPoints(s.geom)).path AS p, (ST_DumpPoints(s.geom)).geom AS g FROM _stage s WHERE s.cd_cnuc IN (SELECT cd_cnuc FROM a)),
             d AS (SELECT a.cd_cnuc, max(greatest(abs(ST_X(a.g) - ST_X(b.g)), abs(ST_Y(a.g) - ST_Y(b.g)))) AS desvio
                   FROM a JOIN b USING (cd_cnuc, p) GROUP BY 1)
        SELECT cd_cnuc, desvio FROM d WHERE desvio < {tol}""")
    cur.execute(f"UPDATE _stage s SET geom = c.geom FROM {T} c, _mesma m WHERE m.cd_cnuc = s.cd_cnuc AND c.cd_cnuc = s.cd_cnuc AND c.vigente_ate IS NULL")
    n = cur.rowcount
    cur.execute("SELECT coalesce(max(desvio), 0) FROM _mesma")
    maior = cur.fetchone()[0]
    log(f"  geometrias iguais as vigentes dentro da precisao do WFS (desvio maximo {maior:.2e} grau): {n}; mantida a do banco")


def camadas_wfs(sessao):
    """[(edicao 'AAAA_MM', nome da camada, titulo)] das camadas CNUC do WFS do MMA na INDE, da mais antiga para a mais nova."""
    r = sessao.get(CFG["wfs"]["url"], params={"service": "WFS", "request": "GetCapabilities", "version": "2.0.0"}, timeout=60)
    r.raise_for_status()
    r.encoding = "utf-8"
    achadas = []
    for bloco in re.findall(r"<(?:wfs:)?FeatureType[ >].*?</(?:wfs:)?FeatureType>", r.text, re.S):
        nome = re.search(r"<(?:wfs:)?Name>([^<]+)", bloco)
        titulo = re.search(r"<(?:wfs:)?Title>([^<]*)", bloco)
        nome, titulo = (nome.group(1) if nome else ""), (titulo.group(1) if titulo else "")
        m = re.search(r"(\d{2})/(\d{4})", titulo)
        if re.search(r"cnuc", nome, re.I) and m:
            achadas.append((f"{m.group(2)}_{m.group(1)}", "atualizado" in titulo.lower(), nome, titulo))
    if not achadas:
        raise RuntimeError(f"nenhuma camada CNUC com edicao no titulo em {CFG['wfs']['url']} (a INDE mudou o servico?): NADA gravado")
    achadas.sort()
    return [(e, n, t) for e, _, n, t in achadas]


def ler_wfs(sessao, camada):
    """Poligonos da camada do WFS -> [(reg, ewkt)], no mesmo formato da leitura do zip. Confere a contagem anunciada pelo servico."""
    url = CFG["wfs"]["url"]
    base = {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": camada}
    h = sessao.get(url, params={**base, "resultType": "hits"}, timeout=120)
    h.raise_for_status()
    m = re.search(r'numberMatched="(\d+)"', h.text)
    anunciado = int(m.group(1)) if m else None
    r = sessao.get(url, params={**base, "outputFormat": "application/json", "srsName": f"urn:ogc:def:crs:EPSG::{SRID}"}, timeout=(30, 900))
    r.raise_for_status()
    feicoes = r.json()["features"]
    if anunciado is None or len(feicoes) != anunciado:
        raise RuntimeError(f"o WFS anunciou {anunciado} feicoes e entregou {len(feicoes)}: NADA gravado")
    fora = set(CFG["wfs"]["campos_fora_do_wfs"])
    faltam = [c for c in CFG["campos_poligonos_esperados"] if c not in fora and c not in feicoes[0]["properties"]]
    if faltam:
        raise RuntimeError(f"camada {camada} sem os campos {faltam} (o MMA mudou o esquema?): NADA gravado")
    registros = []
    for f in feicoes:
        p = f["properties"]
        reg = {c: None for c in CAMPOS}
        reg.update(camada_origem="poligonos", cd_cnuc=texto(p.get("cd_cnuc")))
        for c in TEXTOS_POL:
            if c not in fora:
                reg[c] = texto(p.get(c))
        for c in NUMERICAS:
            reg[c] = numero(p.get(c))
        registros.append((reg, wfs.ewkt_de_geojson(f["geometry"], SRID) if f.get("geometry") else None))
    return registros, anunciado


def ler_zip(zip_path):
    """Poligonos e pontos do zip do CNUC -> [(reg, geom_hex_ou_None)] (a edicao e preenchida por quem chama)."""
    with zipfile.ZipFile(zip_path) as z:
        shps = [n for n in z.namelist() if n.lower().endswith(".shp")]
    pontos = [n for n in shps if n.lower().endswith("_pontos.shp")]
    polis = [n for n in shps if n not in pontos]
    if len(polis) != 1 or len(pontos) != 1:
        raise RuntimeError(f"o zip deveria ter 1 shapefile de poligonos e 1 de pontos, achei {shps}: NADA gravado")
    registros = []                                                # (reg, wkb_poligono_ou_None)
    meta_p, geoms_p, col_p = ler_shapefile(zip_path, polis[0])
    faltam = [c for c in CFG["campos_poligonos_esperados"] if c not in col_p]
    if faltam:
        raise RuntimeError(f"shapefile de poligonos sem os campos {faltam} (o MMA mudou o esquema?): NADA gravado")
    for i in range(len(geoms_p)):
        reg = {c: None for c in CAMPOS}
        reg.update(camada_origem="poligonos", cd_cnuc=texto(col_p["cd_cnuc"][i]))
        for c in TEXTOS_POL:
            reg[c] = texto(col_p[c][i])
        for c in NUMERICAS:
            reg[c] = numero(col_p[c][i])
        registros.append((reg, bytes(geoms_p[i]).hex() if geoms_p[i] is not None else None))
    meta_t, geoms_t, col_t = ler_shapefile(zip_path, pontos[0])
    faltam = [c for c in CFG["campos_pontos_esperados"] if c not in col_t]
    if faltam:
        raise RuntimeError(f"shapefile de pontos sem os campos {faltam} (o MMA mudou o esquema?): NADA gravado")
    for i in range(len(geoms_t)):
        reg = {c: None for c in CAMPOS}
        reg.update(camada_origem="pontos", cd_cnuc=texto(col_t["cd_cnuc"][i]))
        for c, f in CAMPO_PONTO.items():
            reg[c] = texto(col_t[f][i])
        reg["siscosmar"] = None if vazio(col_t["SisCosMar"][i]) else int(col_t["SisCosMar"][i])
        g = geoms_t[i]
        if g is not None:
            wkb = bytes(g)
            e = "<" if wkb[0] == 1 else ">"
            if struct.unpack_from(e + "I", wkb, 1)[0] != 1:
                raise RuntimeError(f"{reg['cd_cnuc']}: geometria do shapefile de pontos nao e Point: NADA gravado")
            reg["longitude_ponto"], reg["latitude_ponto"] = struct.unpack_from(e + "dd", wkb, 5)
        registros.append((reg, None))
    log(f"  {len(geoms_p):,} poligonos e {len(geoms_t):,} pontos do zip".replace(",", "."))
    return registros


def verificar(conn):
    """Lista as camadas CNUC do WFS da INDE e compara a edicao mais recente com a do banco. Nao grava."""
    sessao = http.sessao()
    camadas = camadas_wfs(sessao)
    log(f"== WFS do MMA na INDE ({CFG['wfs']['url']}): {len(camadas)} camadas CNUC")
    for e, n, t in camadas:
        log(f"  {e} | {n} | {t}")
    ed_banco = None
    cur = conn.cursor()
    cur.execute("SELECT to_regclass(%s)", (CFG["destino_padrao"],))
    if cur.fetchone()[0]:
        cur.execute(f"SELECT max(edicao), count(*) FILTER (WHERE vigente_ate IS NULL), count(*) FILTER (WHERE vigente_ate IS NULL AND camada_origem = 'pontos') "
                    f"FROM {CFG['destino_padrao']}")
        ed_banco, n, n_pontos = cur.fetchone()
        log(f"  banco: edicao mais recente carregada = {ed_banco}, {n} UCs vigentes ({n_pontos} so com ponto, que o WFS nao traz)")
    ultima = camadas[-1][0]
    if ed_banco is None or ultima > ed_banco:
        log(f"  RESULTADO: HA EDICAO NOVA NO WFS ({ultima}, mais nova que a do banco): rode o pipeline.")
    else:
        log(f"  RESULTADO: a edicao mais recente do WFS e {ultima}; o banco tem {ed_banco}. Nada a carregar.")


def main():
    tratar_sigterm()
    ap = argparse.ArgumentParser(description="CNUC (WFS da INDE, ou zip em bruto/) -> espelho versionado de vetorial.mma_unidades_conservacao")
    ap.add_argument("--verificar", action="store_true")
    ap.add_argument("--camada", help="camada do WFS (ex.: MMA:cnuc_26_07_31); padrao: a edicao mais recente")
    ap.add_argument("--arquivo", help="usa este zip (bruto/cnuc_AAAA_MM.zip, com poligonos e pontos) em vez do WFS")
    ap.add_argument("--simular", action="store_true")
    ap.add_argument("--forcar", action="store_true", help="no modo WFS, baixa e reconcilia mesmo que a fonte seja igual ao banco")
    ap.add_argument("--aceitar-queda", action="store_true")
    ap.add_argument("--destino", default=CFG["destino_padrao"], help="schema.tabela (precisa existir)")
    args = ap.parse_args()
    if not re.fullmatch(r"[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*", args.destino):
        raise SystemExit("--destino deve ser schema.tabela em minusculas")
    if args.arquivo and args.camada:
        raise SystemExit("use --arquivo (zip) ou --camada (WFS), nao os dois")
    T = args.destino
    conn = db.conectar()
    if args.verificar:
        verificar(conn)
        return 0
    t0 = time.time()
    modo_wfs = not args.arquivo
    if modo_wfs:
        sessao = http.sessao()
        camadas = camadas_wfs(sessao)
        if args.camada:
            achada = [c for c in camadas if c[1] == args.camada]
            if not achada:
                raise SystemExit(f"camada {args.camada} nao existe no WFS (tem: {', '.join(c[1] for c in camadas)})")
            edicao, camada, titulo = achada[0]
        else:
            edicao, camada, titulo = camadas[-1]
        cur0 = conn.cursor()
        cur0.execute("SELECT max(edicao) FROM " + T)
        ed_banco = cur0.fetchone()[0]
        if ed_banco and edicao < ed_banco and not args.camada:
            raise SystemExit(f"a edicao mais recente do WFS ({edicao}) e mais antiga que a do banco ({ed_banco}): nada a fazer")
        log(f"== CNUC {edicao}: camada {camada} ({titulo}) do WFS {CFG['wfs']['url']}")
        # leitura previa (regra de 2026-12-01): impressao dos atributos da camada (sem geometria, ~1,5 MB); se for igual a da ultima coleta, nao baixa os poligonos
        da_fonte = [c for c in CFG["campos_poligonos_esperados"] if c not in CFG["wfs"]["campos_fora_do_wfs"]]
        imp_n, imp_md5 = impressao.impressao(sessao, CFG["wfs"]["url"], camada, da_fonte, "cd_cnuc", extra={"srsName": f"urn:ogc:def:crs:EPSG::{SRID}"})
        imp = impressao.texto(imp_n, imp_md5, camada)
        pular, motivo = impressao.decidir(conn, T, "poligonos", imp, CFG["wfs"]["reverificar_dias"], args.forcar, "camada_origem = 'poligonos'")
        log(f"  leitura previa ({imp_n} UCs, impressao {imp_md5[:10]}): {motivo}")
        if pular and not args.simular:
            log("nada a fazer: a fonte esta igual ao banco; os poligonos nao foram baixados.")
            return 0
        registros, anunciado = ler_wfs(sessao, camada)
        origem = f"WFS {camada}"
        url_coleta = f"{CFG['wfs']['url']}?typeNames={camada}"
        metodo = "WFS da INDE (geoservicos.inde.gov.br), camada da edicao mais recente; so poligonos"
        escopo = "c.camada_origem = 'poligonos'"        # as UCs so com ponto nao estao no WFS: nao podem ser fechadas por ausencia
        hash_fonte = None
        edicao_coleta = imp                           # catalogo.coletas.edicao guarda a impressao: e ela que a leitura previa compara
        nota_edicao = f"Edicao CNUC {edicao}, WFS da INDE (poligonos; as UCs so com ponto vem do zip manual)."
    else:
        zip_path, edicao = escolher_arquivo(args)
        hash_fonte = sha256(zip_path)
        log(f"== CNUC {edicao}: {zip_path.name} ({zip_path.stat().st_size / 1e6:.1f} MB, sha256 {hash_fonte[:16]}...)")
        registros = ler_zip(zip_path)
        origem, url_coleta, escopo, edicao_coleta = zip_path.name, CFG["url_pagina"], None, edicao
        metodo = "zip baixado manualmente pelo usuario (autorizado) e colocado em bruto/"
        nota_edicao = f"Edicao CNUC {edicao}, carga manual autorizada (shapefile so em SharePoint)."
    for reg, _ in registros:
        reg["edicao"] = edicao
        m = re.search(r"(\d{4})$", reg["cria_ano"] or "")
        reg["ano_criacao"] = int(m.group(1)) if m else None
    cds = [r["cd_cnuc"] for r, _ in registros]
    if any(c is None for c in cds):
        raise RuntimeError("UC sem cd_cnuc: NADA gravado")
    if len(registros) < CFG["linhas_minimas"]:
        raise RuntimeError(f"so {len(registros)} UCs em {origem} (esperado mais de {CFG['linhas_minimas']}): NADA gravado")
    log(f"  {len(registros):,} UCs lidas ({len(set(cds)):,} cd_cnuc distintos)".replace(",", "."))

    fonte = db.id_fonte(conn, CFG["fonte"])
    with Carga(conn, "mma_unidades_conservacao", dataset=T, parametros={**vars(args), "edicao": edicao, "origem": origem, "sha256": hash_fonte}, simular=args.simular) as carga:
        cur = conn.cursor()
        cols = ", ".join(f"{c} {COLS_STAGE.get(c, 'text')}" for c in CAMPOS)
        cur.execute(f"CREATE TEMP TABLE _stage ({cols}, geom geometry, geom_anomala boolean DEFAULT false, geom_origem_texto text) ON COMMIT DROP")
        with cur.copy(f"COPY _stage ({', '.join(CAMPOS)}, geom) FROM STDIN") as copia:
            for reg, geom in registros:
                copia.write_row([reg[c] for c in CAMPOS] + [geom])
        carga.lidas += len(registros)
        cx = CFG["caixa_brasil"]
        caixa = f"ST_MakeEnvelope({cx['lon_min']}, {cx['lat_min']}, {cx['lon_max']}, {cx['lat_max']}, {SRID})"
        cur.execute(f"UPDATE _stage SET geom = ST_SetSRID(geom, {SRID}) WHERE geom IS NOT NULL")
        cur.execute("SELECT count(*) FILTER (WHERE geom IS NOT NULL AND NOT ST_IsValid(geom)) FROM _stage")
        invalidas = cur.fetchone()[0]
        cur.execute(f"UPDATE _stage SET geom_anomala = true, geom_origem_texto = ST_AsEWKT(geom), geom = NULL WHERE geom IS NOT NULL AND NOT (geom @ {caixa})")
        anomalas = cur.rowcount
        cur.execute(f"UPDATE _stage SET geom_anomala = true WHERE camada_origem = 'pontos' AND longitude_ponto IS NOT NULL AND "
                    f"NOT (ST_SetSRID(ST_MakePoint(longitude_ponto, latitude_ponto), {SRID}) @ {caixa})")
        anomalas += cur.rowcount
        if anomalas:
            carga.avisos.append(f"{anomalas} UC(s) com geometria fora da caixa do Brasil (poligono: geom NULL e texto original; ponto: marcado)")
        cur.execute(f"ALTER TABLE _stage ALTER COLUMN geom TYPE geometry(MultiPolygon, {SRID}) USING ST_Multi(geom)")
        cur.execute("DELETE FROM _stage s USING (SELECT ctid AS c, row_number() OVER (PARTITION BY cd_cnuc ORDER BY ctid) AS rn FROM _stage) r WHERE s.ctid = r.c AND r.rn > 1")
        if cur.rowcount:
            carga.avisos.append(f"{cur.rowcount} cd_cnuc repetido(s) entre os shapefiles (vale o primeiro)")
        cur.execute("CREATE UNIQUE INDEX ON _stage (cd_cnuc)")
        if modo_wfs:
            ajustar_ao_vigente(conn, T, carga)
            cur.execute("SELECT count(*) FILTER (WHERE geom IS NOT NULL AND NOT ST_IsValid(geom)) FROM _stage")
            invalidas = cur.fetchone()[0]                   # depois do ajuste: as que o WFS arredondou e o banco ja tinha validas nao contam
        if invalidas:
            carga.avisos.append(f"{invalidas} poligono(s) invalido(s) pelo PostGIS (gravados como vieram)")
        cur.execute("ANALYZE _stage")
        log(f"  poligonos invalidos: {invalidas} | geometrias fora do Brasil: {anomalas}")
        stats = espelho.reconciliar(conn, T, ["cd_cnuc"], COMPARAR, CAMPOS, fonte=fonte, id_carga=carga.id, max_queda=CFG["max_queda"],
                                    aceitar_queda=args.aceitar_queda, simular=args.simular, escopo_sql=escopo, log=log)
        if args.simular:
            conn.rollback()
            log("SIMULACAO: nada foi gravado.")
            return 0
        cur.execute("INSERT INTO catalogo.coletas (dataset, recorte, fonte, url, metodo, total_anunciado, linhas_lidas, novos, versoes_novas, fechados, "
                    "inalterados, id_carga, observacao, reabertos, edicao) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (T, "poligonos" if modo_wfs else "todas", "MMA (CNUC)", url_coleta, metodo, len(registros), len(registros),
                     stats["novos"], stats["alterados"], stats["ausentes"], stats["inalterados"], carga.id,
                     f"{origem}{' sha256 ' + hash_fonte if hash_fonte else ''}; edicao {edicao}; {anomalas} geometrias fora do Brasil; {invalidas} poligonos invalidos", stats["reabertos"], edicao_coleta))
        registrar_dataset(conn, "MMA - Unidades de conservacao (CNUC)", T, fonte, ano_referencia=int(edicao[:4]), licenca=CFG["licenca"], tipo="vetor",
                          observacoes=f"{nota_edicao} Ver fontes/mma/unidades_conservacao/LEIAME_unidades_conservacao.md.")
        conn.commit()
        carga.inseridas += stats["inseridos"]
        carga.atualizadas += stats["ausentes"]
        log(f"== fim em {time.time() - t0:.0f} s: GRAVADO ({stats['inseridos']:,} versoes inseridas, {stats['reabertos']:,} reabertas, "
            f"{stats['ausentes']:,} fechadas por ausencia)".replace(",", "."))
        return 0


if __name__ == "__main__":
    sys.exit(main())
