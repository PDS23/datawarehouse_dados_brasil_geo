"""Domínios e regiões naturais dos biomas do Brasil (IBGE, 1:250.000) -> vetorial.ibge_dominios_naturais, vetorial.ibge_regioes_naturais e dim.biomas.geom.

Fonte: servidor de arquivos do IBGE (geoftp), pasta `biomas/dominios_regioes_naturais_do_brasil/AAAA/`, um zip com as duas camadas.
O pipeline descobre a edição mais recente pela listagem do diretório, baixa o zip, confere e lê os shapefiles. Sem arquivo manual.

O que faz, e o que NÃO faz (mesma regra de dim.municipios; são camadas de referência de uma publicação, não uma fonte viva):
  - tabela vazia: carrega a edição inteira;
  - tabela já com dados: NÃO altera nada; compara com a edição lida e relata (feições novas, ausentes, atributos e geometrias diferentes);
  - dim.biomas.geom: preenche a geometria de quem está sem, com a união dos domínios naturais do bioma. Quem já tem geometria só é comparado.
  - nunca apaga.

Uso (a partir da raiz do repositório):
  .\\infra\\scripts\\dw.ps1 etl fontes/ibge/biomas/scripts/biomas.py [--verificar | --simular | --edicao AAAA]
  --verificar: só lista as edições do IBGE e o que o banco tem (não baixa o zip).
  --simular: faz tudo numa transação que é desfeita no fim (o download acontece; nada é gravado).
"""
import argparse
import re
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import yaml

from dwlib import db, http
from dwlib.bdia import baixar, texto
from dwlib.catalogo import Carga, registrar_dataset
from dwlib.sinais import tratar_sigterm

RAIZ = Path(__file__).resolve().parents[1]          # fontes/ibge/biomas

# Mesma métrica de dim.municipios: área da diferença simétrica em fração da área antiga.
TOL_IGUAL = 1e-6        # abaixo disso a geometria é a mesma (ruído de digitalização)
TOL_GRANDE = 1e-3       # acima disso a mudança é relevante (0,1% da área)


def log(*a):
    print(*a, flush=True)


def edicoes(sessao, url_base):
    r = sessao.get(url_base, timeout=60)
    r.raise_for_status()
    achadas = sorted(set(re.findall(r'href="(\d{4})/"', r.text)))
    if not achadas:
        raise RuntimeError(f"nenhuma pasta AAAA em {url_base} (o IBGE mudou a organizacao?): NADA gravado")
    return achadas


def ler_camada(shp, mapa, chave, minimo, srid):
    """Lê o shapefile inteiro (52 e 271 feições: cabe na memória). Devolve [(valores na ordem de mapa, wkb_hex)]."""
    from pyogrio import read_info
    from pyogrio.raw import read
    info = read_info(str(shp))
    crs = str(info.get("crs"))
    if str(srid) not in crs:
        raise RuntimeError(f"{shp.name}: CRS {crs} (esperado EPSG:{srid}): NADA gravado")
    campos = [str(c).lower() for c in info["fields"]]
    faltam = [c for c in mapa.values() if c not in campos]
    if faltam:
        raise RuntimeError(f"{shp.name}: faltam os campos {faltam} (o IBGE mudou o esquema?): NADA gravado")
    if info["features"] < minimo:
        raise RuntimeError(f"{shp.name}: so {info['features']} feicoes (esperado pelo menos {minimo}): NADA gravado")
    meta, _, geoms, valores = read(str(shp))
    col = {str(c).lower(): valores[i] for i, c in enumerate(meta["fields"])}
    linhas, vistos = [], set()
    for i in range(len(geoms)):
        reg = [texto(col[campo][i]) for campo in mapa.values()]
        k = reg[list(mapa).index(chave)]
        if k is None or k in vistos:
            raise RuntimeError(f"{shp.name}: chave {chave} vazia ou repetida ({k}): NADA gravado")
        if geoms[i] is None:
            raise RuntimeError(f"{shp.name}: feicao {k} sem geometria: NADA gravado")
        vistos.add(k)
        linhas.append((reg, bytes(geoms[i]).hex()))
    return linhas


def processar_camada(conn, nome, camada, linhas, fonte, srid, carga):
    """Carrega (tabela vazia) ou compara (tabela com dados). Retorna o resumo."""
    destino, chave, mapa = camada["destino"], camada["chave"], list(camada["colunas"])
    tmp = f"_s_{nome}"
    cur = conn.cursor()
    cur.execute(f"DROP TABLE IF EXISTS {tmp}")
    cur.execute(f"CREATE TEMP TABLE {tmp} ({', '.join(c + ' text' for c in mapa)}, geom geometry) ON COMMIT DROP")
    with cur.copy(f"COPY {tmp} ({', '.join(mapa)}, geom) FROM STDIN") as copia:
        for reg, wkb in linhas:
            copia.write_row(reg + [wkb])
    cur.execute(f"ALTER TABLE {tmp} ALTER COLUMN geom TYPE geometry(MultiPolygon, {srid}) USING ST_Multi(ST_SetSRID(geom, {srid}))")
    cur.execute(f"SELECT count(*) FILTER (WHERE NOT ST_IsValid(geom)) FROM {tmp}")
    invalidas = cur.fetchone()[0]
    if invalidas:
        carga.avisos.append(f"{destino}: {invalidas} poligono(s) invalido(s) pelo PostGIS (gravados como vieram)")
    carga.lidas += len(linhas)
    cur.execute(f"SELECT count(*) FROM {destino}")
    existentes = cur.fetchone()[0]
    log(f"== {destino}: {len(linhas)} feicoes lidas ({invalidas} invalidas) | no banco: {existentes}")

    if existentes == 0:
        cur.execute(f"INSERT INTO {destino} ({', '.join(mapa)}, geom, id_fonte, importado_em) "
                    f"SELECT {', '.join(mapa)}, geom, %s, current_date FROM {tmp} ORDER BY {chave}", (fonte,))
        carga.inseridas += cur.rowcount
        log(f"  tabela vazia: {cur.rowcount} feicoes carregadas")
        return {"carregadas": cur.rowcount}

    # tabela com dados: so compara
    atributos = [c for c in mapa if c != chave]
    dif_attr = " OR ".join(f"b.{c} IS DISTINCT FROM s.{c}" for c in atributos)
    cur.execute(f"SELECT count(*) FROM {tmp} s WHERE NOT EXISTS (SELECT 1 FROM {destino} b WHERE b.{chave} = s.{chave})")
    so_fonte = cur.fetchone()[0]
    cur.execute(f"SELECT count(*) FROM {destino} b WHERE NOT EXISTS (SELECT 1 FROM {tmp} s WHERE s.{chave} = b.{chave})")
    so_banco = cur.fetchone()[0]
    cur.execute(f"SELECT count(*) FROM {destino} b JOIN {tmp} s USING ({chave}) WHERE {dif_attr}")
    attr_dif = cur.fetchone()[0]
    cur.execute(f"""CREATE TEMP TABLE _cmp ON COMMIT DROP AS
        SELECT b.{chave} AS k, b.geom AS g_ant, s.geom AS g_nov, NULL::double precision AS dif
        FROM {destino} b JOIN {tmp} s USING ({chave})""")
    cur.execute("UPDATE _cmp SET dif = 0 WHERE ST_Equals(ST_SnapToGrid(g_ant, 1e-7), ST_SnapToGrid(g_nov, 1e-7))")
    cur.execute("UPDATE _cmp SET dif = ST_Area(ST_SymDifference(g_ant, g_nov)) / NULLIF(ST_Area(g_ant), 0) WHERE dif IS NULL AND ST_IsValid(g_nov) AND ST_IsValid(g_ant)")
    cur.execute(f"SELECT count(*) FILTER (WHERE dif <= {TOL_IGUAL}), count(*) FILTER (WHERE dif > {TOL_IGUAL} AND dif <= {TOL_GRANDE}), "
                f"count(*) FILTER (WHERE dif > {TOL_GRANDE}), count(*) FILTER (WHERE dif IS NULL) FROM _cmp")
    iguais, pequenas, grandes, nao_medidas = cur.fetchone()
    cur.execute("SELECT k, round((dif * 100)::numeric, 4) FROM _cmp WHERE dif > %s ORDER BY dif DESC LIMIT 8", (TOL_IGUAL,))
    maiores = cur.fetchall()
    cur.execute("DROP TABLE _cmp")
    log(f"  comparacao com o banco (nada e alterado): so na fonte {so_fonte} | so no banco {so_banco} | atributos diferentes {attr_dif} | "
        f"geometria igual {iguais}, mudanca pequena {pequenas}, mudanca grande {grandes}, nao medida {nao_medidas}")
    for k, pct in maiores:
        log(f"    {chave} {k}: geometria difere em {pct}% da area")
    if so_fonte or so_banco or attr_dif or pequenas or grandes:
        carga.avisos.append(f"{destino}: a edicao lida difere do banco (so fonte {so_fonte}, so banco {so_banco}, atributos {attr_dif}, "
                            f"geometrias {pequenas + grandes}); nada foi alterado")
    return {"so_fonte": so_fonte, "so_banco": so_banco, "atributos": attr_dif, "pequenas": pequenas, "grandes": grandes}


def geometria_dos_biomas(conn, fonte, srid, carga):
    """dim.biomas.geom = uniao dos dominios naturais do bioma. So preenche quem esta sem geometria; os demais sao comparados."""
    cur = conn.cursor()
    cur.execute(f"""CREATE TEMP TABLE _bio ON COMMIT DROP AS
        SELECT codigo_bioma::smallint AS id_bioma,
               ST_Multi(ST_CollectionExtract(ST_UnaryUnion(ST_Collect(geom)), 3))::geometry(MultiPolygon, {srid}) AS geom
        FROM vetorial.ibge_dominios_naturais WHERE geom IS NOT NULL GROUP BY 1""")
    cur.execute("SELECT count(*) FROM _bio")
    n = cur.fetchone()[0]
    cur.execute("SELECT b.id_bioma FROM _bio b WHERE NOT EXISTS (SELECT 1 FROM dim.biomas d WHERE d.id_bioma = b.id_bioma)")
    desconhecidos = [r[0] for r in cur.fetchall()]
    if desconhecidos:
        raise RuntimeError(f"biomas dos dominios que nao existem em dim.biomas: {desconhecidos}: NADA gravado")
    cur.execute("UPDATE dim.biomas d SET geom = b.geom, id_fonte = %s, importado_em = current_date FROM _bio b WHERE b.id_bioma = d.id_bioma AND d.geom IS NULL", (fonte,))
    preenchidos = cur.rowcount
    carga.atualizadas += preenchidos
    cur.execute("""SELECT d.id_bioma, d.nome_bioma, ST_Area(ST_SymDifference(d.geom, b.geom)) / NULLIF(ST_Area(d.geom), 0)
                   FROM dim.biomas d JOIN _bio b USING (id_bioma) WHERE d.geom IS NOT NULL ORDER BY 1""")
    diferentes = [(i, nm, dif) for i, nm, dif in cur.fetchall() if dif is not None and dif > TOL_GRANDE]
    cur.execute("SELECT count(*) FROM dim.biomas WHERE geom IS NULL")
    sem = cur.fetchone()[0]
    log(f"== dim.biomas: {n} biomas na uniao dos dominios | geometria preenchida em {preenchidos} | continuam sem geometria: {sem}")
    for i, nm, dif in diferentes:
        log(f"    bioma {i} {nm}: a geometria do banco difere da uniao dos dominios em {dif * 100:.4f}% da area (nada alterado)")
    if diferentes:
        carga.avisos.append(f"dim.biomas: {len(diferentes)} geometria(s) diferem da uniao dos dominios; nada foi alterado")
    return preenchidos


def main():
    tratar_sigterm()
    cfg = yaml.safe_load((RAIZ / "config.yaml").read_text(encoding="utf-8"))
    ap = argparse.ArgumentParser(description="IBGE, dominios e regioes naturais dos biomas -> vetorial.ibge_dominios_naturais, vetorial.ibge_regioes_naturais, dim.biomas.geom")
    ap.add_argument("--verificar", action="store_true", help="so lista as edicoes do IBGE e o que o banco tem")
    ap.add_argument("--edicao", help="ano da edicao (padrao: a mais recente do IBGE)")
    ap.add_argument("--simular", action="store_true", help="nao grava nada (transacao desfeita)")
    args = ap.parse_args()

    conn = db.conectar()
    sessao = http.sessao()
    vers = edicoes(sessao, cfg["url_base"])
    edicao = args.edicao or vers[-1]
    if edicao not in vers:
        raise SystemExit(f"edicao {edicao} nao existe no IBGE (tem: {', '.join(vers)})")
    if args.verificar:
        cur = conn.cursor()
        ref = []
        for c in cfg["camadas"].values():
            cur.execute("SELECT to_regclass(%s)", (c["destino"],))
            if cur.fetchone()[0]:
                cur.execute(f"SELECT count(*) FROM {c['destino']}")
                n = cur.fetchone()[0]
                cur.execute("SELECT ano_referencia FROM catalogo.datasets WHERE schema_tabela = %s", (c["destino"],))
                r = cur.fetchone()
                log(f"banco: {c['destino']} com {n} feicoes, edicao {r[0] if r else 'nao registrada'}")
                ref.append(str(r[0]) if r and r[0] else "")
            else:
                log(f"banco: {c['destino']} nao existe (rode fontes/ibge/biomas/sql/01_tabelas.sql)")
                ref.append("")
        log(f"IBGE: edicoes {', '.join(vers)}; a mais recente e {vers[-1]}")
        log("RESULTADO: " + ("HA EDICAO NOVA para conferir." if any(r < vers[-1] for r in ref) else "o banco ja tem a edicao mais recente."))
        return 0

    t0 = time.time()
    url = cfg["url_base"] + f"{edicao}/" + cfg["arquivo"].format(ano=edicao)
    fonte = db.id_fonte(conn, cfg["fonte"])
    with tempfile.TemporaryDirectory() as tmp:
        zip_path = Path(tmp) / "biomas.zip"
        n_bytes, hash_zip = baixar(sessao, url, zip_path, cfg["tamanho_minimo_bytes"])
        log(f"== IBGE dominios e regioes naturais {edicao}: {n_bytes / 1e6:.0f} MB baixados em {time.time() - t0:.0f} s (sha256 {hash_zip[:16]}...)")
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(Path(tmp) / "shp")
        camadas = {}
        for nome, c in cfg["camadas"].items():
            shp = Path(tmp) / "shp" / (c["shapefile"].format(ano=edicao) + ".shp")
            if not shp.exists():
                raise RuntimeError(f"o zip nao traz {shp.name} (o IBGE mudou a organizacao?): NADA gravado")
            camadas[nome] = ler_camada(shp, c["colunas"], c["chave"], c["linhas_minimas"], cfg["srid"])

        # Uma carga por camada: o registro de versoes do banco (catalogo.versoes_fonte) e por dataset.
        for nome, c in cfg["camadas"].items():
            with Carga(conn, "ibge_biomas", dataset=c["destino"], parametros={**vars(args), "camada": nome, "edicao": edicao, "sha256": hash_zip},
                       simular=args.simular) as carga:
                resumo = processar_camada(conn, nome, c, camadas[nome], fonte, cfg["srid"], carga)
                if nome == "dominios":                      # dim.biomas deriva dos dominios
                    carga.analisar = ["dim.biomas"]
                    geometria_dos_biomas(conn, fonte, cfg["srid"], carga)
                if args.simular:
                    conn.rollback()
                    log(f"SIMULACAO ({nome}): nada foi gravado.")
                    continue
                sem_diferenca = "carregadas" not in resumo and not any(resumo.values())
                conn.cursor().execute(
                    "INSERT INTO catalogo.coletas (dataset, recorte, fonte, url, metodo, total_anunciado, linhas_lidas, novos, versoes_novas, fechados, "
                    "inalterados, id_carga, observacao, reabertos, edicao) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 0, 0, %s, %s, %s, 0, %s)",
                    (c["destino"], "todas", "IBGE (dominios e regioes naturais)", url,
                     "listagem do geoftp do IBGE -> zip da edicao mais recente; carrega so tabela vazia, senao compara", len(camadas[nome]),
                     len(camadas[nome]), resumo.get("carregadas", 0), len(camadas[nome]) if sem_diferenca else 0, carga.id,
                     f"sha256 {hash_zip}", edicao))
                registrar_dataset(conn, c["titulo"], c["destino"], fonte, ano_referencia=int(edicao), licenca=cfg["licenca"], tipo="vetor",
                                  observacoes=f"Edicao {edicao} (1:250.000), zip {url.rsplit('/', 1)[-1]}. Ver {cfg['pasta']}/LEIAME_biomas.md.")
                conn.commit()
        log(f"== fim em {time.time() - t0:.0f} s" + (" (simulacao)" if args.simular else ": GRAVADO"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
