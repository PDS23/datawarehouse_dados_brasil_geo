"""Autos de infração do IBAMA (CSV dos dados abertos) -> vetorial.ibama_autos_infracao, como ESPELHO VERSIONADO.

Baixa o zip (um CSV por ano do auto, ~125 MB, regerado todo dia pelo IBAMA) e reconcilia com o banco igual ao IBAMA/embargos, ao SICAR e ao DETER
(regras em dwlib/espelho.py): auto novo entra; alterado fecha a versão antiga e insere a nova; auto que a fonte deixou de publicar tem a versão
fechada (nada é apagado na coleta); auto que sumiu e voltou idêntico tem a versão reaberta.

Uso (a partir da raiz do repositório):
  .\\infra\\scripts\\dw.ps1 etl fontes/ibama/autos_infracao/scripts/autos_infracao.py [opções]

  OPÇÕES: --simular (reconcilia e relata, nada é gravado) | --guardar-bruto (guarda o zip em bruto/; por padrão NÃO, porque traz CPF completo)
          --aceitar-queda | --destino SCHEMA.TABELA (padrão: o do config.yaml; a tabela precisa existir: sql/01_tabela.sql)

Particularidades (ver LEIAME_autos_infracao.md):
  - chave: SEQ_AUTO_INFRACAO; os ~7,3 mil autos do aplicativo AI-e vêm sem ele e usam AIE|NUM|SER|ORIGEM|PROCESSO (única nas 714 mil linhas);
  - dado pessoal: tudo entra como o IBAMA publica, exceto o CPF de pessoa física (11 dígitos, com ou sem pontuação), que vira HMAC-SHA256 com a MESMA chave
    dos embargos (fontes/ibama/embargos/segredo), para cruzar a mesma pessoa nas duas tabelas;
  - ULTIMA_ATUALIZACAO_RELATORIO muda em todas as linhas todo dia: é guardada, mas não entra na comparação;
  - o cabeçalho de cada CSV tem de ser exatamente o esperado (84 colunas); se o IBAMA mudar o esquema, nada é gravado;
  - coordenada (0, 0) ou fora do Brasil não vira ponto (coordenada_suspeita); a área autuada (polígono) só existe em ~0,5% dos autos.
"""
import argparse
import csv
import hashlib
import hmac
import io
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import yaml

from dwlib import db, espelho, http
from dwlib.catalogo import Carga, registrar_dataset
from dwlib.sinais import tratar_sigterm

RAIZ = Path(__file__).resolve().parents[1]               # fontes/ibama/autos_infracao
CFG = yaml.safe_load((RAIZ / "config.yaml").read_text(encoding="utf-8"))
SRID = CFG["srid_gravado"]

# (coluna no banco, coluna no CSV, tipo SQL). A ordem é a do CSV.
T_TEXTO, T_BIGINT, T_NUM, T_DUPLA, T_TS = "text", "bigint", "numeric", "double precision", "timestamp"
COLUNAS = [
    ("seq_auto_infracao", "SEQ_AUTO_INFRACAO", T_BIGINT),
    ("des_status_formulario", "DES_STATUS_FORMULARIO", T_TEXTO),
    ("ds_sit_auto_aie", "DS_SIT_AUTO_AIE", T_TEXTO),
    ("sit_cancelado", "SIT_CANCELADO", T_TEXTO),
    ("num_auto_infracao", "NUM_AUTO_INFRACAO", T_TEXTO),
    ("ser_auto_infracao", "SER_AUTO_INFRACAO", T_TEXTO),
    ("cd_original_auto_infracao", "CD_ORIGINAL_AUTO_INFRACAO", T_TEXTO),
    ("tipo_auto", "TIPO_AUTO", T_TEXTO),
    ("tipo_multa", "TIPO_MULTA", T_TEXTO),
    ("val_auto_infracao", "VAL_AUTO_INFRACAO", T_NUM),
    ("fundamentacao_multa", "FUNDAMENTACAO_MULTA", T_TEXTO),
    ("patrimonio_apuracao", "PATRIMONIO_APURACAO", T_TEXTO),
    ("gravidade_infracao", "GRAVIDADE_INFRACAO", T_TEXTO),
    ("cd_nivel_gravidade", "CD_NIVEL_GRAVIDADE", T_TEXTO),
    ("motivacao_conduta", "MOTIVACAO_CONDUTA", T_TEXTO),
    ("efeito_meio_ambiente", "EFEITO_MEIO_AMBIENTE", T_TEXTO),
    ("efeito_saude_publica", "EFEITO_SAUDE_PUBLICA", T_TEXTO),
    ("passivel_recuperacao", "PASSIVEL_RECUPERACAO", T_TEXTO),
    ("unid_arrecadacao", "UNID_ARRECADACAO", T_TEXTO),
    ("des_auto_infracao", "DES_AUTO_INFRACAO", T_TEXTO),
    ("dat_hora_auto_infracao", "DAT_HORA_AUTO_INFRACAO", T_TS),
    ("forma_entrega", "FORMA_ENTREGA", T_TEXTO),
    ("dat_ciencia_autuacao", "DAT_CIENCIA_AUTUACAO", T_TS),
    ("dt_fato_infracional", "DT_FATO_INFRACIONAL", T_TS),
    ("dt_inicio_ato_inequivoco", "DT_INICIO_ATO_INEQUIVOCO", T_TS),
    ("dt_fim_ato_inequivoco", "DT_FIM_ATO_INEQUIVOCO", T_TS),
    ("ds_unid_conciliacao", "DS_UNID_CONCILIACAO", T_TEXTO),
    ("cod_municipio", "COD_MUNICIPIO", T_TEXTO),
    ("municipio", "MUNICIPIO", T_TEXTO),
    ("uf", "UF", T_TEXTO),
    ("num_processo", "NUM_PROCESSO", T_TEXTO),
    ("nu_processo_formatado", "NU_PROCESSO_FORMATADO", T_TEXTO),
    ("cod_infracao", "COD_INFRACAO", T_TEXTO),
    ("des_infracao", "DES_INFRACAO", T_TEXTO),
    ("tipo_infracao", "TIPO_INFRACAO", T_TEXTO),
    ("cd_receita_auto_infracao", "CD_RECEITA_AUTO_INFRACAO", T_TEXTO),
    ("des_receita", "DES_RECEITA", T_TEXTO),
    ("tp_pessoa_infrator", "TP_PESSOA_INFRATOR", T_TEXTO),
    ("num_pessoa_infrator", "NUM_PESSOA_INFRATOR", T_BIGINT),
    ("nome_infrator", "NOME_INFRATOR", T_TEXTO),
    ("cpf_cnpj_infrator", "CPF_CNPJ_INFRATOR", T_TEXTO),
    ("qt_area", "QT_AREA", T_NUM),
    ("infracao_area", "INFRACAO_AREA", T_TEXTO),
    ("des_outros_tipo_area", "DES_OUTROS_TIPO_AREA", T_TEXTO),
    ("classificacao_area", "CLASSIFICACAO_AREA", T_TEXTO),
    ("ds_fator_ajuste", "DS_FATOR_AJUSTE", T_TEXTO),
    ("num_longitude_auto", "NUM_LONGITUDE_AUTO", T_DUPLA),
    ("num_latitude_auto", "NUM_LATITUDE_AUTO", T_DUPLA),
    ("ds_wkt", "DS_WKT", T_TEXTO),
    ("des_local_infracao", "DES_LOCAL_INFRACAO", T_TEXTO),
    ("ds_referencia_acao_fiscalizatoria", "DS_REFERENCIA_ACAO_FISCALIZATORIA", T_TEXTO),
    ("unidade_conservacao", "UNIDADE_CONSERVACAO", T_TEXTO),
    ("id_sicafi_biomas_atingidos_infracao", "ID_SICAFI_BIOMAS_ATINGIDOS_INFRACAO", T_TEXTO),
    ("ds_biomas_atingidos", "DS_BIOMAS_ATINGIDOS", T_TEXTO),
    ("seq_notificacao", "SEQ_NOTIFICACAO", T_BIGINT),
    ("seq_acao_fiscalizatoria", "SEQ_ACAO_FISCALIZATORIA", T_BIGINT),
    ("cd_acao_fiscalizatoria", "CD_ACAO_FISCALIZATORIA", T_TEXTO),
    ("unid_controle", "UNID_CONTROLE", T_TEXTO),
    ("tipo_acao", "TIPO_ACAO", T_TEXTO),
    ("operacao", "OPERACAO", T_TEXTO),
    ("denuncia_sisliv", "DENUNCIA_SISLIV", T_TEXTO),
    ("seq_ordem_fiscalizacao", "SEQ_ORDEM_FISCALIZACAO", T_BIGINT),
    ("ordem_fiscalizacao", "ORDEM_FISCALIZACAO", T_TEXTO),
    ("unid_ordenadora", "UNID_ORDENADORA", T_TEXTO),
    ("seq_solicitacao_recurso", "SEQ_SOLICITACAO_RECURSO", T_BIGINT),
    ("solicitacao_recurso", "SOLICITACAO_RECURSO", T_TEXTO),
    ("operacao_sol_recurso", "OPERACAO_SOL_RECURSO", T_TEXTO),
    ("dt_lancamento", "DT_LANCAMENTO", T_TS),
    ("tp_ult_alteracao", "TP_ULT_ALTERACAO", T_TEXTO),
    ("dt_ult_alteracao", "DT_ULT_ALTERACAO", T_TS),
    ("justificativa_alteracao", "JUSTIFICATIVA_ALTERACAO", T_TEXTO),
    ("geom_wkt", "WKT_GE_AREA_AUTUADA", T_TEXTO),
    ("dt_ult_alter_geom", "DT_ULT_ALTER_GEOM", T_TS),
    ("tp_origem_ge_area_autuada", "TP_ORIGEM_GE_AREA_AUTUADA", T_TEXTO),
    ("ds_erro_ge_area_autuada", "DS_ERRO_GE_AREA_AUTUADA", T_TEXTO),
    ("ds_wkt_ge_area_autuada_com_erro", "DS_WKT_GE_AREA_AUTUADA_COM_ERRO", T_TEXTO),
    ("st_auto_migrado_aie", "ST_AUTO_MIGRADO_AIE", T_TEXTO),
    ("ds_enquadramento_administrativo", "DS_ENQUADRAMENTO_ADMINISTRATIVO", T_TEXTO),
    ("ds_enquadramento_nao_administrativo", "DS_ENQUADRAMENTO_NAO_ADMINISTRATIVO", T_TEXTO),
    ("ds_enquadramento_complementar", "DS_ENQUADRAMENTO_COMPLEMENTAR", T_TEXTO),
    ("cd_termos_apreensao", "CD_TERMOS_APREENSAO", T_TEXTO),
    ("cd_termos_embargos", "CD_TERMOS_EMBARGOS", T_TEXTO),
    ("tp_origem_registro_auto", "TP_ORIGEM_REGISTRO_AUTO", T_TEXTO),
    ("ultima_atualizacao_relatorio", "ULTIMA_ATUALIZACAO_RELATORIO", T_TS),
]
CABECALHO = [c[1] for c in COLUNAS]
TIPOS = {c[0]: c[2] for c in COLUNAS}
POS = {c[1]: i for i, c in enumerate(COLUNAS)}
# campos gravados na tabela (geom_wkt vira geom; o CPF entra como hash e cpf_cnpj_infrator só guarda o que não é CPF)
CAMPOS = ["chave_auto"] + [c[0] for c in COLUNAS if c[0] != "geom_wkt"] + ["tipo_doc_infrator", "cpf_infrator_hash", "id_estado", "id_municipio", "coordenada_suspeita"]
NAO_COMPARAR = {"chave_auto", "ultima_atualizacao_relatorio"}
COMPARAR = [c for c in CAMPOS if c not in NAO_COMPARAR] + ["geom_anomala", "geom_origem_texto"]


def log(*a):
    print(*a, flush=True)


def converter(coluna, v):
    v = v.strip()
    if v == "":
        return None
    tipo = TIPOS[coluna]
    if tipo == T_TS:
        for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(v, f)
            except ValueError:
                pass
        raise ValueError(f"{coluna}: data fora do padrao ({v})")
    if tipo == T_DUPLA:
        return float(v.replace(",", "."))
    if tipo == T_NUM:
        return Decimal(v.replace(",", "."))
    if tipo == T_BIGINT:
        d = Decimal(v)                                    # ids vêm como 1186000.0
        if d != d.to_integral_value():
            raise ValueError(f"{coluna}: valor nao inteiro ({v})")
        return int(d)
    return v


def chave_hash():
    """Chave do HMAC do CPF: a MESMA dos embargos do IBAMA (variável DW_CHAVE_HASH_CPF ou o arquivo). Nunca é impressa; aqui nunca é criada."""
    env = os.environ.get("DW_CHAVE_HASH_CPF")
    if env:
        return env.encode("utf-8")
    arq = (RAIZ / CFG["arquivo_chave_hash"]).resolve()
    if not arq.exists():
        raise SystemExit(f"chave do hash de CPF nao encontrada ({arq}): ela e criada pela carga dos embargos do IBAMA; criar outra aqui impediria cruzar as duas tabelas")
    return arq.read_text(encoding="utf-8").strip().encode("utf-8")


ANEL = re.compile(r"\(([^()]*)\)")


def aneis_invalidos(wkt):
    """True se algum anel do WKT nao fecha (primeiro ponto != ultimo) ou tem menos de 4 pontos: o PostGIS recusa o WKT inteiro nesses casos."""
    for m in ANEL.finditer(wkt):
        pts = [p.strip() for p in m.group(1).split(",")]
        if len(pts) < 4 or pts[0] != pts[-1]:
            return True
    return False


def baixar(sessao, destino):
    """Baixa o zip para `destino` (em blocos). Retorna (bytes, last-modified)."""
    r = sessao.get(CFG["url_zip"], stream=True, timeout=(30, 600))
    r.raise_for_status()
    esperado = int(r.headers.get("content-length", 0))
    n = 0
    with open(destino, "wb") as f:
        for bloco in r.iter_content(1 << 20):
            f.write(bloco)
            n += len(bloco)
    if esperado and n != esperado:
        raise RuntimeError(f"download truncado: {n} de {esperado} bytes: NADA gravado")
    if n < CFG["tamanho_minimo_bytes"]:
        raise RuntimeError(f"arquivo com {n} bytes (esperado mais de {CFG['tamanho_minimo_bytes']}): o IBAMA trocou o arquivo? NADA gravado")
    return n, r.headers.get("last-modified")


def linhas(zip_path):
    """Todas as linhas de todos os CSVs do zip (cabeçalho conferido em cada um), uma a uma."""
    csv.field_size_limit(sys.maxsize)
    with zipfile.ZipFile(zip_path) as z:
        membros = sorted(n for n in z.namelist() if n.lower().endswith(".csv"))
        if not membros:
            raise RuntimeError("zip sem CSV: NADA gravado")
        for nome in membros:
            with z.open(nome) as f:
                rd = csv.reader(io.TextIOWrapper(f, encoding="utf-8-sig", newline=""), delimiter=CFG["delimitador"])
                cab = next(rd)
                if cab != CABECALHO:
                    faltam, sobram = [c for c in CABECALHO if c not in cab], [c for c in cab if c not in CABECALHO]
                    raise RuntimeError(f"cabecalho de {nome} mudou: faltam {faltam}, novas {sobram}: NADA gravado")
                for l in rd:
                    yield l


def main():
    tratar_sigterm()
    ap = argparse.ArgumentParser(description="Autos de infracao do IBAMA (CSV dos dados abertos) -> espelho versionado de vetorial.ibama_autos_infracao")
    ap.add_argument("--simular", action="store_true")
    ap.add_argument("--guardar-bruto", action="store_true")
    ap.add_argument("--aceitar-queda", action="store_true")
    ap.add_argument("--destino", default=CFG["destino_padrao"], help="schema.tabela (precisa existir)")
    args = ap.parse_args()
    if not re.fullmatch(r"[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*", args.destino):
        raise SystemExit("--destino deve ser schema.tabela em minusculas")
    T = args.destino
    t0 = time.time()
    chave = chave_hash()
    cx = CFG["caixa_brasil"]

    with tempfile.TemporaryDirectory() as tmp:
        zip_local = Path(tmp) / "auto_infracao_csv.zip"
        n_bytes, modificado = baixar(http.sessao(), zip_local)
        log(f"== IBAMA autos de infracao: zip baixado, {n_bytes / 1e6:.0f} MB em {time.time() - t0:.0f} s (last-modified: {modificado})")
        conn = db.conectar()
        fonte = db.id_fonte(conn, CFG["fonte"])
        with Carga(conn, "ibama_autos_infracao", dataset=T, parametros=vars(args), simular=args.simular) as carga:
            cur = conn.cursor()
            cur.execute("SET statement_timeout = 0")
            cols_stage = ", ".join(f"{c} {TIPOS[c]}" for c, _, _ in COLUNAS)
            cur.execute(f"CREATE TEMP TABLE _stage (chave_auto text, {cols_stage}, tipo_doc_infrator text, cpf_infrator_hash text, id_estado smallint, "
                        "id_municipio integer, coordenada_suspeita boolean, geom geometry, geom_anomala boolean DEFAULT false, geom_origem_texto text) ON COMMIT DROP")
            nomes = [c for c, _, _ in COLUNAS]
            lidos = malformadas = cpfs = cnpjs = outros = suspeitas = abertos = 0
            with cur.copy(f"COPY _stage (chave_auto, {', '.join(nomes)}, tipo_doc_infrator, cpf_infrator_hash, coordenada_suspeita, geom_anomala, geom_origem_texto) FROM STDIN") as copia:
                for l in linhas(zip_local):
                    if len(l) != len(CABECALHO):
                        malformadas += 1
                        continue
                    reg = {c: converter(c, v) for (c, _, _), v in zip(COLUNAS, l)}
                    lidos += 1
                    seq = reg["seq_auto_infracao"]
                    reg["chave_auto"] = str(seq) if seq is not None else "AIE|" + "|".join(l[POS[k]].strip() for k in ("NUM_AUTO_INFRACAO", "SER_AUTO_INFRACAO", "TP_ORIGEM_REGISTRO_AUTO", "NUM_PROCESSO"))
                    doc = (reg["cpf_cnpj_infrator"] or "").strip()
                    digitos = re.sub(r"\D", "", doc)
                    tipo_doc = cpf_hash = None
                    if doc:
                        if len(digitos) == 11 and re.fullmatch(r"\d{11}|\d{3}\.\d{3}\.\d{3}-\d{2}", doc):
                            tipo_doc, cpf_hash, cpfs = "CPF", hmac.new(chave, digitos.encode("ascii"), hashlib.sha256).hexdigest(), cpfs + 1
                            reg["cpf_cnpj_infrator"] = None              # CPF de pessoa fisica NAO e guardado
                        elif len(digitos) == 14 and re.fullmatch(r"\d{14}|\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", doc):
                            tipo_doc, cnpjs = "CNPJ", cnpjs + 1
                        else:
                            tipo_doc, outros = "OUTRO", outros + 1
                    reg["tipo_doc_infrator"], reg["cpf_infrator_hash"] = tipo_doc, cpf_hash
                    lon, lat = reg["num_longitude_auto"], reg["num_latitude_auto"]
                    susp = bool(lon is not None and lat is not None and not (cx["lon_min"] <= lon <= cx["lon_max"] and cx["lat_min"] <= lat <= cx["lat_max"]))
                    suspeitas += susp
                    wkt = reg["geom_wkt"]
                    if wkt and not re.match(r"\s*(MULTI)?POLYGON\s*\(", wkt, re.I):
                        raise RuntimeError(f"{reg['chave_auto']}: geometria da area autuada que nao e POLYGON/MULTIPOLYGON ({wkt[:40]}): NADA gravado")
                    anomala, origem = False, None
                    if wkt and aneis_invalidos(wkt):             # anel aberto: nao vira geometria; o texto original fica em geom_origem_texto
                        anomala, origem, reg["geom_wkt"] = True, f"SRID={SRID};{wkt}", None
                        abertos += 1
                    copia.write_row([reg["chave_auto"]] + [reg[c] for c in nomes] + [reg["tipo_doc_infrator"], reg["cpf_infrator_hash"], susp, anomala, origem])
            if lidos < CFG["linhas_minimas"]:
                raise RuntimeError(f"so {lidos} linhas no zip (esperado mais de {CFG['linhas_minimas']}): NADA gravado")
            if malformadas:
                raise RuntimeError(f"{malformadas} linha(s) com numero de colunas diferente do cabecalho: NADA gravado")
            carga.lidas += lidos
            if abertos:
                carga.avisos.append(f"{abertos} poligono(s) com anel aberto ou curto, gravados com geom NULL e o texto original (geom_anomala)")
            log(f"  {lidos:,} autos lidos | CPF {cpfs:,} (so hash) | CNPJ {cnpjs:,} | outro documento {outros:,} | coordenadas fora do Brasil ou (0,0) {suspeitas:,}".replace(",", "."))

            caixa = f"ST_MakeEnvelope({cx['lon_min']}, {cx['lat_min']}, {cx['lon_max']}, {cx['lat_max']}, {SRID})"
            cur.execute(f"UPDATE _stage SET geom = ST_SetSRID(ST_GeomFromText(geom_wkt), {SRID}) WHERE geom_wkt IS NOT NULL")
            cur.execute("SELECT count(*) FILTER (WHERE geom IS NOT NULL), count(*) FILTER (WHERE geom IS NOT NULL AND NOT ST_IsValid(geom)) FROM _stage")
            com_geom, invalidas = cur.fetchone()
            cur.execute(f"UPDATE _stage SET geom_anomala = true, geom_origem_texto = ST_AsEWKT(geom), geom = NULL WHERE geom IS NOT NULL AND NOT (geom @ {caixa})")
            fora = cur.rowcount
            if fora:
                carga.avisos.append(f"{fora} poligono(s) fora do Brasil, gravados com geom NULL e o texto original")
            if invalidas:
                carga.avisos.append(f"{invalidas} poligono(s) invalido(s) pelo PostGIS (gravados como vieram)")
            cur.execute(f"ALTER TABLE _stage ALTER COLUMN geom TYPE geometry(MultiPolygon, {SRID}) USING ST_Multi(geom)")
            cur.execute("UPDATE _stage s SET id_estado = e.id_estado FROM dim.estados e WHERE e.sigla_uf = upper(trim(s.uf))")
            cur.execute("UPDATE _stage s SET id_municipio = m.id_municipio FROM dim.municipios m WHERE trim(s.cod_municipio) ~ '^[0-9]{7}$' "
                        "AND m.id_municipio = trim(s.cod_municipio)::integer")
            cur.execute("UPDATE _stage s SET id_municipio = m.id_municipio FROM dim.municipios m WHERE s.id_municipio IS NULL AND trim(s.cod_municipio) ~ '^[0-9]{6}$' "
                        "AND m.id_municipio / 10 = trim(s.cod_municipio)::integer")
            cur.execute("SELECT count(*) FILTER (WHERE id_estado IS NULL), count(*) FILTER (WHERE id_municipio IS NULL) FROM _stage")
            sem_uf, sem_mun = cur.fetchone()
            log(f"  poligonos {com_geom:,} ({invalidas} invalidos, {abertos} com anel aberto, {fora} fora do Brasil) | sem id_estado {sem_uf:,} | sem id_municipio {sem_mun:,}".replace(",", "."))
            cur.execute("DELETE FROM _stage s USING (SELECT ctid AS c, row_number() OVER (PARTITION BY chave_auto ORDER BY ctid) AS rn FROM _stage) r "
                        "WHERE s.ctid = r.c AND r.rn > 1")
            if cur.rowcount:
                carga.avisos.append(f"{cur.rowcount} chave_auto repetida(s) na coleta (vale a primeira)")
            cur.execute("CREATE UNIQUE INDEX ON _stage (chave_auto)")
            cur.execute("ANALYZE _stage")

            stats = espelho.reconciliar(conn, T, ["chave_auto"], COMPARAR, CAMPOS, fonte=fonte, id_carga=carga.id, max_queda=CFG["max_queda"],
                                        aceitar_queda=args.aceitar_queda, simular=args.simular, log=log)
            if args.simular:
                conn.rollback()
                log("SIMULACAO: nada foi gravado.")
                return 0
            cur.execute("INSERT INTO catalogo.coletas (dataset, recorte, fonte, url, metodo, total_anunciado, linhas_lidas, novos, versoes_novas, fechados, "
                        "inalterados, id_carga, observacao, reabertos) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        (T, "todos", "IBAMA (dados abertos, CSV)", CFG["url_zip"], "zip de CSVs (um por ano) baixado em uma requisicao", lidos, lidos, stats["novos"],
                         stats["alterados"], stats["ausentes"], stats["inalterados"], carga.id,
                         f"last-modified {modificado}; {suspeitas} coordenadas fora do Brasil ou (0,0); {abertos + fora} poligonos anomalos", stats["reabertos"]))
            registrar_dataset(conn, "IBAMA - Autos de infracao", T, fonte, ano_referencia=date.today().year, licenca=CFG["licenca"], tipo="vetor",
                              observacoes="auto_infracao_csv.zip dos dados abertos do IBAMA (regerado diariamente). Espelho versionado; o CPF de pessoa fisica so como hash. "
                                          "Ver fontes/ibama/autos_infracao/LEIAME_autos_infracao.md.")
            conn.commit()
            carga.inseridas += stats["inseridos"]
            carga.atualizadas += stats["ausentes"]
            if args.guardar_bruto:
                destino = RAIZ / "bruto" / "auto_infracao_csv.zip"
                destino.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(zip_local, destino)
                log(f"  bruto guardado em {destino.name} (ATENCAO: traz CPF completo; a pasta bruto/ fica fora do git)")
            log(f"== fim em {time.time() - t0:.0f} s: GRAVADO ({stats['inseridos']:,} versoes inseridas, {stats['reabertos']:,} reabertas, "
                f"{stats['ausentes']:,} fechadas por ausencia)".replace(",", "."))
            return 0


if __name__ == "__main__":
    sys.exit(main())
