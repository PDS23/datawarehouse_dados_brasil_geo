"""Autos de infração do ICMBio -> vetorial.icmbio_autos_infracao, como ESPELHO VERSIONADO.

Lê a camada pública "autos_infracao_icmbio" do FeatureServer do ArcGIS Online do ICMBio (paginada de 2.000 em 2.000 por OBJECTID, SIRGAS 2000; um ponto por auto) e reconcilia
igual às outras fontes (regras em dwlib/espelho.py): auto novo entra; alterado fecha a versão antiga e insere a nova; o que a camada deixou de publicar tem a versão fechada
(nada é apagado); o que sumiu e voltou idêntico tem a versão reaberta.

DADO PESSOAL (mesma decisão do IBAMA): o nome do autuado entra como a fonte publica; CPF de pessoa física NÃO é guardado, só o HMAC-SHA256 (dwlib/documento.py, mesma chave do IBAMA);
CNPJ e texto livre entram como vêm. Se não houver a chave, o pipeline para (não cria chave nova: dois hashes com chaves diferentes não casariam).

Uso (a partir da raiz do repositório):
  .\\infra\\scripts\\dw.ps1 etl fontes/icmbio/autos_infracao/scripts/autos_infracao.py [opções]

  OPÇÕES: --verificar (só consulta a camada: total e data da última edição na origem x o que o banco tem; não baixa nem grava)
          --forcar (baixa mesmo que a camada pareça igual ao banco) | --simular | --aceitar-queda
          --destino SCHEMA.TABELA (padrão: o do config.yaml; a tabela precisa existir: sql/01_tabela.sql)

Leitura prévia (regra da agenda): antes de baixar, compara o total de autos e a data da última edição da camada com o que está guardado em catalogo.coletas.edicao
("ed:<total>:<AAAA-MM-DD>"); se forem iguais, os autos vigentes do banco batem com o total e a última coleta tem menos de `reverificar_dias`, não baixa nada.
Chave: numero_ai|serie|origem (única nos 42.452 autos; numero_ai sozinho repete).
"""
import argparse
import re
import sys
import time
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import yaml

from dwlib import db, documento, espelho, http
from dwlib.catalogo import Carga, registrar_dataset
from dwlib.sinais import tratar_sigterm

RAIZ = Path(__file__).resolve().parents[1]               # fontes/icmbio/autos_infracao
CFG = yaml.safe_load((RAIZ / "config.yaml").read_text(encoding="utf-8"))
SRID = CFG["srid_gravado"]

TEXTOS = ["numero_ai", "serie", "origem", "tipo", "embargo", "apreensao", "autuado", "cpf_cnpj", "desc_ai", "desc_sanc", "data", "ano", "artigo_1", "artigo_2", "tipo_infra",
          "nome_uc", "cnuc", "municipio", "uf", "termos_emb", "termos_apr", "ordem_fisc", "processo", "julgamento", "ngi", "ct", "gr", "gr_nome"]
CAMPOS = (["chave_auto", "objectid", "vw_num_aut", "valor_mult"] + TEXTOS[:7] + ["tipo_doc_autuado", "doc_valido", "cpf_autuado_hash"] + TEXTOS[7:]
          + ["data_auto", "id_estado"])
COLS_STAGE = {"objectid": "bigint", "vw_num_aut": "numeric", "valor_mult": "numeric", "doc_valido": "boolean", "id_estado": "smallint", "data_auto": "date"}
NAO_COMPARAR = {"chave_auto", "objectid", "vw_num_aut"}
COMPARAR = [c for c in CAMPOS if c not in NAO_COMPARAR] + ["geom_anomala", "geom_origem_texto"]
REVERIFICAR_DIAS = 30


def log(*a):
    print(*a, flush=True)


def texto(v):
    """A fonte usa ' ' (espaço) e 'None' no lugar de vazio."""
    if v is None:
        return None
    v = str(v).strip()
    return None if v in ("", "None", "nan") else v


def info_camada(sessao):
    r = sessao.get(CFG["url_camada"], params={"f": "json"}, timeout=60)
    r.raise_for_status()
    d = r.json()
    c = sessao.get(CFG["url_camada"] + "/query", params={"where": "1=1", "returnCountOnly": "true", "f": "json"}, timeout=60)
    c.raise_for_status()
    editado = (d.get("editingInfo") or {}).get("dataLastEditDate")
    return d, c.json()["count"], (datetime.fromtimestamp(editado / 1000, timezone.utc).date() if editado else None)


def baixar(sessao, total):
    """Todas as feições (atributos + ponto), paginadas por OBJECTID. Confere o total."""
    feicoes, off = [], 0
    while True:
        r = sessao.get(CFG["url_camada"] + "/query", params={"where": "1=1", "outFields": "*", "outSR": SRID, "orderByFields": "OBJECTID", "resultOffset": off,
                                                             "resultRecordCount": CFG["pagina"], "f": "json"}, timeout=(30, 300))
        r.raise_for_status()
        fs = r.json().get("features", [])
        if not fs:
            break
        feicoes += fs
        off += len(fs)
        if len(fs) < CFG["pagina"]:
            break
    if len(feicoes) != total:
        raise RuntimeError(f"baixou {len(feicoes)} feicoes, a camada anuncia {total}: NADA gravado")
    return feicoes


def estado_banco(cur, T):
    """(autos vigentes, ultima edicao guardada, data da ultima coleta) ou (0, None, None) se ainda nao ha carga."""
    cur.execute("SELECT to_regclass(%s)", (T,))
    if not cur.fetchone()[0]:
        return 0, None, None
    cur.execute(f"SELECT count(*) FROM {T} WHERE vigente_ate IS NULL")
    n = cur.fetchone()[0]
    cur.execute("SELECT edicao, coletado_em::date FROM catalogo.coletas WHERE dataset = %s AND edicao LIKE 'ed:%%' ORDER BY id DESC LIMIT 1", (T,))
    r = cur.fetchone()
    return n, (r[0] if r else None), (r[1] if r else None)


def main():
    tratar_sigterm()
    ap = argparse.ArgumentParser(description="ICMBio, autos de infracao (camada publica do ArcGIS Online) -> espelho versionado de vetorial.icmbio_autos_infracao")
    ap.add_argument("--verificar", action="store_true")
    ap.add_argument("--forcar", action="store_true")
    ap.add_argument("--simular", action="store_true")
    ap.add_argument("--aceitar-queda", action="store_true")
    ap.add_argument("--destino", default=CFG["destino_padrao"], help="schema.tabela (precisa existir)")
    args = ap.parse_args()
    if not re.fullmatch(r"[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*", args.destino):
        raise SystemExit("--destino deve ser schema.tabela em minusculas")
    T = args.destino
    conn = db.conectar()
    sessao = http.sessao()
    d, total, editado = info_camada(sessao)
    faltam = [c for c in CFG["campos_esperados"] if c not in {f["name"] for f in d["fields"]}]
    if faltam:
        raise RuntimeError(f"camada sem os campos {faltam} (o ICMBio mudou o esquema?): NADA gravado")
    edicao = f"ed:{total}:{editado}"
    cur0 = conn.cursor()
    n_banco, ed_banco, ultima = estado_banco(cur0, T)
    log(f"origem: {total} autos, camada editada em {editado} | banco: {n_banco} vigentes, edicao guardada {ed_banco}, ultima coleta {ultima}")
    if args.verificar:
        return 0
    if (not args.forcar and ed_banco == edicao and n_banco == total and ultima is not None and (date.today() - ultima).days < REVERIFICAR_DIAS):
        log(f"== ICMBio autos de infracao: a camada e o banco estao iguais ({edicao}); nada a baixar (use --forcar para ler mesmo assim)")
        return 0
    if total < CFG["linhas_minimas"]:
        raise RuntimeError(f"a camada anuncia so {total} autos (esperado mais de {CFG['linhas_minimas']}): NADA gravado")
    chave = documento.chave()
    if chave is None:
        raise RuntimeError("sem a chave do HMAC do CPF (DW_CHAVE_HASH_CPF ou fontes/ibama/embargos/segredo/chave_hash_cpf.key): NADA gravado")

    t0 = time.time()
    feicoes = baixar(sessao, total)
    log(f"== ICMBio, autos de infracao: {len(feicoes):,} autos baixados em {time.time() - t0:.0f} s (camada editada em {editado})".replace(",", "."))
    registros = []                                                # (reg, (x, y) ou None)
    n_cpf = n_cnpj = n_outro = n_invalidos = n_data_ruim = 0
    for f in feicoes:
        p = f["attributes"]
        reg = {c: None for c in CAMPOS}
        reg["objectid"] = int(p["OBJECTID"])
        reg["vw_num_aut"] = None if p.get("vw_num_aut") is None else Decimal(repr(p["vw_num_aut"]))
        reg["valor_mult"] = None if p.get("valor_mult") is None else Decimal(repr(p["valor_mult"]))
        for c in TEXTOS:
            reg[c] = texto(p.get(c))
        reg["chave_auto"] = "|".join([reg["numero_ai"] or "", reg["serie"] or "", reg["origem"] or ""])
        tipo, digitos, valido = documento.classificar(reg["cpf_cnpj"])
        reg["tipo_doc_autuado"], reg["doc_valido"] = tipo, valido
        if tipo == "CPF":
            reg["cpf_autuado_hash"] = documento.hash_cpf(digitos, chave)
            reg["cpf_cnpj"] = None                               # CPF de pessoa fisica NAO e guardado
            n_cpf += 1
        elif tipo == "CNPJ":
            reg["cpf_cnpj"] = digitos
            n_cnpj += 1
        elif tipo == "OUTRO":
            n_outro += 1
        n_invalidos += valido is False
        m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", reg["data"] or "")
        try:
            reg["data_auto"] = date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None
        except ValueError:
            reg["data_auto"] = None
        n_data_ruim += bool(reg["data"]) and reg["data_auto"] is None
        g = f.get("geometry")
        registros.append((reg, (g["x"], g["y"]) if g and g.get("x") is not None and g.get("y") is not None else None))
    chaves = [r["chave_auto"] for r, _ in registros]
    if len(set(chaves)) != len(chaves):
        raise RuntimeError(f"{len(chaves) - len(set(chaves))} chave_auto repetida(s) (o ICMBio mudou a identidade dos autos?): NADA gravado")
    log(f"  CPF (so hash): {n_cpf:,} | CNPJ: {n_cnpj:,} | texto/outro: {n_outro} | documentos com digito verificador errado: {n_invalidos} | datas fora do padrao: {n_data_ruim}".replace(",", "."))

    fonte = db.id_fonte(conn, CFG["fonte"])
    with Carga(conn, "icmbio_autos_infracao", dataset=T, parametros={**vars(args), "camada_editada_em": str(editado)}, simular=args.simular) as carga:
        cur = conn.cursor()
        cols = ", ".join(f"{c} {COLS_STAGE.get(c, 'text')}" for c in CAMPOS)
        cur.execute(f"CREATE TEMP TABLE _stage ({cols}, x double precision, y double precision, geom geometry, geom_anomala boolean DEFAULT false, geom_origem_texto text) ON COMMIT DROP")
        with cur.copy(f"COPY _stage ({', '.join(CAMPOS)}, x, y) FROM STDIN") as copia:
            for reg, xy in registros:
                copia.write_row([reg[c] for c in CAMPOS] + (list(xy) if xy else [None, None]))
        carga.lidas += len(registros)
        cur.execute(f"UPDATE _stage SET geom = ST_SetSRID(ST_MakePoint(x, y), {SRID}) WHERE x IS NOT NULL AND y IS NOT NULL")
        sem_geom = sum(1 for _, xy in registros if xy is None)
        cx = CFG["caixa_brasil"]
        caixa = f"ST_MakeEnvelope({cx['lon_min']}, {cx['lat_min']}, {cx['lon_max']}, {cx['lat_max']}, {SRID})"
        cur.execute(f"UPDATE _stage SET geom_anomala = true, geom_origem_texto = ST_AsEWKT(geom), geom = NULL WHERE geom IS NOT NULL AND NOT (geom @ {caixa})")
        anomalas = cur.rowcount
        if anomalas:
            carga.avisos.append(f"{anomalas} ponto(s) fora da caixa do Brasil (geom NULL e texto original)")
        cur.execute(f"ALTER TABLE _stage ALTER COLUMN geom TYPE geometry(Point, {SRID})")
        cur.execute("UPDATE _stage s SET id_estado = e.id_estado FROM dim.estados e WHERE e.sigla_uf = upper(trim(s.uf))")
        cur.execute("SELECT count(*) FILTER (WHERE id_estado IS NULL) FROM _stage")
        sem_uf = cur.fetchone()[0]
        if sem_uf:
            carga.avisos.append(f"{sem_uf} auto(s) sem id_estado (uf vazia ou fora de dim.estados)")
        cur.execute("CREATE UNIQUE INDEX ON _stage (chave_auto)")
        cur.execute("ANALYZE _stage")
        log(f"  sem ponto: {sem_geom} | fora do Brasil: {anomalas} | sem id_estado: {sem_uf}")
        stats = espelho.reconciliar(conn, T, ["chave_auto"], COMPARAR, CAMPOS, fonte=fonte, id_carga=carga.id, max_queda=CFG["max_queda"],
                                    aceitar_queda=args.aceitar_queda, simular=args.simular, log=log)
        if args.simular:
            conn.rollback()
            log("SIMULACAO: nada foi gravado.")
            return 0
        cur.execute("INSERT INTO catalogo.coletas (dataset, recorte, fonte, url, metodo, total_anunciado, linhas_lidas, novos, versoes_novas, fechados, "
                    "inalterados, id_carga, observacao, reabertos, edicao) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (T, "todos", "ICMBio (autos de infracao)", CFG["url_camada"], "camada publica do ArcGIS Online (FeatureServer, paginada por OBJECTID)",
                     total, len(registros), stats["novos"], stats["alterados"], stats["ausentes"], stats["inalterados"], carga.id,
                     f"camada editada em {editado}; CPF so como hash; {sem_geom} sem ponto; {anomalas} fora do Brasil", stats["reabertos"], edicao))
        registrar_dataset(conn, "ICMBio - Autos de infracao", T, fonte, ano_referencia=(editado.year if editado else None), licenca=CFG["licenca"], tipo="vetor",
                          observacoes="Camada publica do ArcGIS Online do ICMBio. CPF so como HMAC (mesma chave do IBAMA). Ver fontes/icmbio/autos_infracao/LEIAME_autos_infracao.md.")
        conn.commit()
        carga.inseridas += stats["inseridos"]
        carga.atualizadas += stats["ausentes"]
        log(f"== fim em {time.time() - t0:.0f} s: GRAVADO ({stats['inseridos']:,} versoes inseridas, {stats['reabertos']:,} reabertas, "
            f"{stats['ausentes']:,} fechadas por ausencia)".replace(",", "."))
        return 0


if __name__ == "__main__":
    sys.exit(main())
