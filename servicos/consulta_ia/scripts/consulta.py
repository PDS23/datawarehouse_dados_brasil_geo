"""Ferramentas do servidor MCP de consulta: funções Python comuns, testáveis sem MCP (o servidor.py só as expõe para a IA).

Cada chamada abre UMA conexão nova como o papel consulta_ia, numa transação somente leitura que termina em ROLLBACK: nada do que a consulta
fizer (nem um set_config) sobrevive à chamada. Proteções do `consultar`, além do privilégio do papel (só SELECT, coluna a coluna):
  - o SQL é embrulhado como subconsulta (SELECT ... FROM (<sql>) AS _q LIMIT n) e enviado com parâmetro, pelo protocolo estendido do
    PostgreSQL, que só aceita um comando: "; DROP ..." ou "; SET ..." viram erro de sintaxe;
  - SET LOCAL statement_timeout a cada chamada; EXPLAIN antes, recusando custo acima do limite do config.yaml;
  - linhas e texto limitados; geometria resumida (tipo, área, comprimento, centroide) em vez do WKB;
  - avisos quando a consulta lê tabela versionada sem filtrar a versão, ou mede área em graus.
"""
import contextlib
import contextvars
import datetime as dt
import decimal
import fnmatch
import json
import os
import re
import threading
import time
import unicodedata
import uuid
from pathlib import Path

import psycopg
import yaml
from psycopg import sql

VERSAO = "0.3.0"   # vai no serverInfo do MCP, em listar_fontes e em cada linha do registro: diz qual código respondeu
RAIZ = Path(__file__).resolve().parents[3]
PASTA = RAIZ / "servicos" / "consulta_ia"
CFG = yaml.safe_load((PASTA / "config.yaml").read_text(encoding="utf-8"))
SCHEMAS = CFG["schemas"]
LIM = CFG["consulta"]
NOME_TABELA = re.compile(r"^[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*$")
MSG_TEMPO = ("passou de {} s e foi cancelada. Filtre por UF/município/bioma, use o índice espacial (ST_Intersects, &&) ou agregue no "
             "banco; cruzamento grande vai em partes (por município).")


class ErroConsulta(Exception):
    """Erro com mensagem pensada para a IA ler e corrigir a consulta."""


# --------------------------------------------------------------------------------------------------------------------------------------
# conexão e registro

def conectar():
    senha = os.environ.get("PGPASSWORD")
    if not senha:
        raise ErroConsulta("PGPASSWORD vazio: no compose ele vem de CONSULTA_IA_PASSWORD (infra/.env).")
    return psycopg.connect(
        host=os.environ.get("PGHOST", "postgis"), port=int(os.environ.get("PGPORT", "5432")),
        dbname=os.environ.get("PGDATABASE", "data_warehouse"), user=os.environ.get("PGUSER", CFG["papel"]),
        password=senha, connect_timeout=15, application_name="consulta_ia",
    )


def _abrir(cur, tempo_s=None):
    """Primeiros comandos de toda transação: somente leitura e com tempo limitado (vale só para esta transação)."""
    cur.execute("SET TRANSACTION READ ONLY")
    cur.execute(sql.SQL("SET LOCAL statement_timeout = {}").format(sql.Literal(f"{int(tempo_s or LIM['tempo_maximo_s'])}s")))


def _ler(consulta, params=None):
    """Consulta interna do servidor (catálogo): devolve lista de dicts."""
    with conectar() as conn, conn.cursor() as cur:
        _abrir(cur, 30)
        cur.execute(consulta, params)
        nomes = [d.name for d in cur.description]
        linhas = [dict(zip(nomes, r)) for r in cur.fetchall()]
        conn.rollback()
    return linhas


# Quem pediu (login do Tailscale no modo HTTP; vazio no stdio, onde o processo é de uma pessoa só). Vai em cada linha do registro.
USUARIO = contextvars.ContextVar("usuario", default=None)
_TRAVA = threading.Lock()
_VAGAS = {}     # usuário -> semáforo; "*" = todas as pessoas juntas


def _vaga(chave, n):
    with _TRAVA:
        if chave not in _VAGAS:
            _VAGAS[chave] = threading.BoundedSemaphore(n)
        return _VAGAS[chave]


@contextlib.contextmanager
def vez(usuario=None):
    """Uma chamada de ferramenta: marca quem pediu e, no modo HTTP (usuario preenchido), respeita os limites de chamadas simultâneas
    (por pessoa e no total; config.yaml, seção http). Cada chamada abre uma conexão, e o papel tem CONNECTION LIMIT: sem este limite,
    uma IA disparando dez consultas em paralelo tomaria todas as conexões e as colegas receberiam erro do banco."""
    marca = USUARIO.set(usuario)
    pegas = []
    try:
        if usuario:
            lim = CFG["http"]
            for chave, n, quem in ((usuario, lim["simultaneas_por_usuario"], "suas"), ("*", lim["simultaneas_total"], "de todos")):
                vaga = _vaga(chave, n)
                if not vaga.acquire(timeout=lim["espera_vaga_s"]):
                    raise ErroConsulta(f"servidor ocupado: já há {n} chamadas {quem} em andamento e nenhuma terminou em "
                                       f"{lim['espera_vaga_s']} s. Espere as anteriores terminarem e mande menos chamadas ao mesmo tempo.")
                pegas.append(vaga)
        yield
    finally:
        for vaga in reversed(pegas):
            vaga.release()
        USUARIO.reset(marca)


def registrar(ferramenta, argumentos, inicio, ok, erro=None, extra=None):
    """Uma linha JSONL por chamada em infra/logs/consulta_ia/AAAA-MM.jsonl. Falha ao gravar o log não derruba a ferramenta."""
    try:
        pasta = RAIZ / CFG["registro"]["pasta"]
        pasta.mkdir(parents=True, exist_ok=True)
        agora = dt.datetime.now().astimezone()
        linha = {"em": agora.isoformat(timespec="seconds"), "versao": VERSAO, "ferramenta": ferramenta, "argumentos": argumentos,
                 "ok": ok, "erro": erro, "tempo_ms": round((time.monotonic() - inicio) * 1000),
                 "origem": os.environ.get("CONSULTA_IA_ORIGEM", "local"),
                 "usuario": USUARIO.get() or os.environ.get("CONSULTA_IA_USUARIO")}
        linha.update(extra or {})
        with open(pasta / f"{agora:%Y-%m}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(linha, ensure_ascii=False, default=str) + "\n")
    except OSError:
        pass


# --------------------------------------------------------------------------------------------------------------------------------------
# valores para JSON

def _valor(v):
    if v is None or isinstance(v, (bool, int)):
        return v
    if isinstance(v, float):
        return v if v == v and abs(v) != float("inf") else str(v)
    if isinstance(v, decimal.Decimal):
        return float(v) if v.is_finite() else str(v)
    if isinstance(v, (dt.date, dt.datetime, dt.time)):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (bytes, memoryview)):
        return f"<binário, {len(bytes(v))} bytes>"
    if isinstance(v, (dict, list)):
        texto = json.dumps(v, ensure_ascii=False, default=str)
        return v if len(texto) <= LIM["texto_maximo"] * 4 else texto[: LIM["texto_maximo"] * 4] + "… [cortado]"
    texto = str(v)
    return texto if len(texto) <= LIM["texto_maximo"] else texto[: LIM["texto_maximo"]] + f"… [cortado, {len(texto)} caracteres]"


# --------------------------------------------------------------------------------------------------------------------------------------
# cache curto (o servidor vive uma sessão; catálogo e documentação mudam pouco)

_CACHE = {}


def _cache(chave, segundos, fabrica):
    """Valor guardado por `segundos`. As ferramentas rodam em threads: no pior caso duas calculam o mesmo valor, sem estrago."""
    agora = time.monotonic()
    achado = _CACHE.get(chave)
    if achado and agora - achado[0] < segundos:
        return achado[1]
    valor = fabrica()
    _CACHE[chave] = (agora, valor)
    return valor


# --------------------------------------------------------------------------------------------------------------------------------------
# retenção (infra/retencao.yaml), cobertura, colunas pessoais e datasets

def _retencao_cfg():
    try:
        return yaml.safe_load((RAIZ / "infra" / "retencao.yaml").read_text(encoding="utf-8")) or {}
    except OSError:
        return {}


def _retencao():
    r = _retencao_cfg()
    pad_rem, pad_sub = r.get("dias_removidas_padrao"), r.get("dias_substituidas_padrao")
    return {t["tabela"]: {"chave_da_versao": t.get("chave"),
                          "dias_guardando_versoes_substituidas": t.get("dias_substituidas", pad_sub),
                          "dias_guardando_registros_retirados": t.get("dias_removidas", pad_rem)}
            for t in r.get("tabelas", [])}


def _pessoais():
    """Colunas declaradas como dado pessoal (infra/diagrama/descricoes_colunas.yaml, colunas_pessoais): a mesma lista que gera as permissões."""
    def ler():
        try:
            y = yaml.safe_load((RAIZ / "infra" / "diagrama" / "descricoes_colunas.yaml").read_text(encoding="utf-8")) or {}
        except OSError:
            return {}
        return {t: set(cols or []) for t, cols in (y.get("colunas_pessoais") or {}).items()}
    return _cache("pessoais", 300, ler)


def _coberturas():
    """Cobertura de cada tabela tirada dos próprios dados, sem varrer nada: os valores de id_estado e id_bioma que as estatísticas do
    planejador (pg_stats, renovadas pelo ANALYZE ao fim de cada carga) conhecem. Texto declarado no config.yaml tem precedência."""
    def calcular():
        stats = _ler("""SELECT s.schemaname || '.' || s.tablename AS tabela, s.attname AS coluna,
                               coalesce(s.most_common_vals::text, '') || ',' || coalesce(s.histogram_bounds::text, '') AS valores
                        FROM pg_stats s WHERE s.attname IN ('id_estado', 'id_bioma') AND s.schemaname = ANY(%s)""", (SCHEMAS,))
        ufs = {r["id_estado"]: r["sigla_uf"] for r in _ler("SELECT id_estado, sigla_uf FROM dim.estados")}
        biomas = {r["id_bioma"]: r["nome_bioma"] for r in _ler("SELECT id_bioma, nome_bioma FROM dim.biomas")}
        achados = {}
        for s in stats:
            achados.setdefault(s["tabela"], {}).setdefault(s["coluna"], set()).update(int(v) for v in re.findall(r"\d+", s["valores"]))
        saida = {}
        for tabela, cols in achados.items():
            partes = []
            b = sorted(biomas[i] for i in cols.get("id_bioma", set()) if i in biomas)
            if b and len(b) < len(biomas):
                partes.append("bioma" + ("s" if len(b) > 1 else "") + ": " + ", ".join(b))
            u = sorted(ufs[i] for i in cols.get("id_estado", set()) if i in ufs)
            if len(u) >= len(ufs):
                partes.append("todas as UFs" if partes else "Brasil (todas as UFs)")
            elif u:
                partes.append((f"{len(u)} UFs: " if len(u) > 1 else "UF: ") + ", ".join(u))
            if partes:
                saida[tabela] = "; ".join(partes)
        saida.update(CFG.get("cobertura") or {})
        return saida
    return _cache("coberturas", 300, calcular)


def _sem_acento(texto):
    return unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().lower()


def _radical(termo):
    """Filtro de listar_fontes por radical, sem acento: 'embargo' acha 'embargadas' (SEMA-MT, ICMBio, Sisema-MG), 'área' acha 'areas'.
    Rodada 3 (04/12/2026): com o exemplo da própria descrição ('embargo'), a IA perdia 3 das 5 bases de embargo."""
    t = _sem_acento(termo).strip()
    return re.sub(r"(oes|aes|os|as|es|o|a|e|s)$", "", t) if len(t) > 4 else t


def _primeira_frase(texto, maximo=200):
    """Primeira frase de uma descrição: corta no primeiro '. ' fora de parênteses (antes cortava também em ';' e partia parênteses)."""
    nivel = 0
    for i, ch in enumerate(texto):
        nivel += (ch == "(") - (ch == ")")
        if ch == "." and nivel <= 0 and (i + 1 == len(texto) or texto[i + 1].isspace()):
            texto = texto[: i + 1]
            break
    return texto if len(texto) <= maximo else texto[:maximo].rsplit(" ", 1)[0] + "…"


CAMPOS_ENXUTOS = ("tabela", "dataset", "fonte", "ano_referencia", "ultima_coleta", "cobertura", "linhas_estimadas_todas_versoes")


def listar_fontes(fonte=None, detalhado=False):
    inicio = time.monotonic()
    args = {"fonte": fonte, "detalhado": detalhado}
    try:
        linhas = _cache("catalogo_fontes", 120, lambda: _ler("""
            SELECT d.nome AS dataset, d.tipo, d.schema_tabela AS tabela, coalesce(f.sigla, f.nome) AS fonte, f.nome AS fonte_nome,
                   f.url AS url_fonte, d.licenca, d.ano_referencia, d.data_importacao,
                   c.ultima AS ultima_coleta, c.primeira AS primeira_coleta_registrada, c.recortes AS recortes_coletados,
                   CASE WHEN to_regclass(d.schema_tabela) IS NULL THEN NULL
                        ELSE (SELECT CASE WHEN reltuples >= 0 THEN reltuples::bigint END FROM pg_class WHERE oid = to_regclass(d.schema_tabela)) END
                        AS linhas_estimadas_todas_versoes,
                   d.observacoes
            FROM catalogo.datasets d
            LEFT JOIN dim.fontes f USING (id_fonte)
            LEFT JOIN LATERAL (SELECT max(coletado_em) AS ultima, min(coletado_em) AS primeira, count(DISTINCT recorte) AS recortes
                               FROM catalogo.coletas c WHERE c.dataset = d.schema_tabela) c ON true
            ORDER BY d.tipo, d.nome, d.ano_referencia"""))
        cob, ret = _coberturas(), _retencao()
        cfg_ret = _retencao_cfg()
        padrao = {"dias_guardando_versoes_substituidas": cfg_ret.get("dias_substituidas_padrao"),
                  "dias_guardando_registros_retirados": cfg_ret.get("dias_removidas_padrao")}
        termo = _radical(fonte)
        datasets, rasters = [], {}
        for l in linhas:
            if termo and not any(termo in _sem_acento(l.get(k)) for k in ("tabela", "fonte", "fonte_nome", "dataset")):
                continue
            if l["tipo"] == "raster":
                anos = rasters.setdefault(l["dataset"], set())
                if l["ano_referencia"]:
                    anos.add(l["ano_referencia"])
                continue
            item = {k: _valor(v) for k, v in l.items() if v is not None}
            item["cobertura"] = cob.get(l["tabela"], "não declarada: ver ler_documentacao")
            r = ret.get(l["tabela"])
            if detalhado:
                if r:
                    item["retencao"] = r
            else:
                item = {k: item[k] for k in CAMPOS_ENXUTOS if k in item}
                if "ultima_coleta" in item:
                    item["ultima_coleta"] = item["ultima_coleta"][:10]
                if r and any(r[k] != padrao[k] for k in padrao):  # só a retenção que foge do padrão
                    item["retencao"] = {k: r[k] for k in padrao}
            datasets.append(item)
        saida = {"servidor": f"consulta-dw {VERSAO}", "datasets": datasets}
        if rasters:
            saida["rasters_fora_do_banco"] = [f"{n} ({', '.join(map(str, sorted(a)))})" if a else n for n, a in rasters.items()]
        saida["retencao_padrao"] = padrao | {"nota": "versões fechadas guardadas por este prazo; antes disso não há como reconstruir o passado"}
        saida["nota"] = ("Datas de coleta em UTC. Cobertura: tirada dos valores de id_estado/id_bioma da própria tabela (ou declarada). "
                         + ("" if detalhado else "Para licença, URL da fonte, observações e retenção por tabela: detalhado=true. ")
                         + "Colunas: descrever_tabela. Metodologia: ler_documentacao.")
        registrar("listar_fontes", args, inicio, True, extra={"n": len(datasets)})
        return saida
    except psycopg.Error as e:
        registrar("listar_fontes", args, inicio, False, str(e))
        raise ErroConsulta(f"falha ao ler o catálogo: {e}") from e


def listar_tabelas(schema=None, incluir_views_geoserver=False):
    inicio = time.monotonic()
    if schema and schema not in SCHEMAS:
        raise ErroConsulta(f"schema '{schema}' fora do acesso; os liberados são: {', '.join(SCHEMAS)}")
    alvo = [schema] if schema else SCHEMAS
    linhas = _ler("""
        SELECT n.nspname || '.' || c.relname AS tabela,
               CASE c.relkind WHEN 'v' THEN 'view' WHEN 'm' THEN 'view materializada' ELSE 'tabela' END AS tipo,
               obj_description(c.oid, 'pg_class') AS descricao,
               CASE WHEN c.relkind IN ('r', 'p') AND c.reltuples >= 0 THEN c.reltuples::bigint END AS linhas_estimadas,
               EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'vigente_ate' AND NOT a.attisdropped) AS versionada,
               EXISTS (SELECT 1 FROM pg_attribute a JOIN pg_type t ON t.oid = a.atttypid
                       WHERE a.attrelid = c.oid AND t.typname IN ('geometry', 'geography') AND NOT a.attisdropped) AS espacial
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = ANY(%s) AND c.relkind IN ('r', 'p', 'v', 'm') AND NOT c.relispartition
          AND has_any_column_privilege(c.oid, 'SELECT')
        ORDER BY 1""", (alvo,))
    tabelas, views_geo = [], []
    for l in linhas:
        if l["tipo"] == "view" and l["tabela"].startswith("vetorial.v_") and not incluir_views_geoserver:
            views_geo.append(l["tabela"])
            continue
        item = {k: _valor(v) for k, v in l.items() if v is not None and v is not False}
        if item.get("descricao"):  # na listagem, só a primeira frase; a descrição inteira está em descrever_tabela
            item["descricao"] = _primeira_frase(item["descricao"])
        tabelas.append(item)
    saida = {"tabelas": tabelas}
    if views_geo:
        saida["views_geoserver"] = {"views": views_geo,
                                    "nota": "Cada vetorial.v_X é o retrato vigente de vetorial.X sem dado pessoal, publicado no GeoServer (QGIS). "
                                            "Para SQL, prefira a tabela com vigente_ate IS NULL. Descrições: incluir_views_geoserver=true."}
    saida["nota"] = ("Descrição resumida (a primeira frase); a inteira, com colunas e chaves, em descrever_tabela. "
                     "Tabelas versionadas trazem também as versões fechadas: retrato atual = vigente_ate IS NULL.")
    registrar("listar_tabelas", {"schema": schema, "incluir_views_geoserver": incluir_views_geoserver}, inicio, True, extra={"n": len(linhas)})
    return saida


def descrever_tabela(tabela):
    inicio = time.monotonic()
    tabela = (tabela or "").strip().lower()
    if not NOME_TABELA.match(tabela):
        raise ErroConsulta("informe a tabela como schema.nome (ex.: vetorial.sicar_imoveis); listar_tabelas mostra as disponíveis")
    if tabela.split(".")[0] not in SCHEMAS:
        raise ErroConsulta(f"schema fora do acesso; os liberados são: {', '.join(SCHEMAS)}")
    info = _ler("""
        SELECT c.oid::bigint AS oid, obj_description(c.oid, 'pg_class') AS descricao, c.relkind::text AS relkind,
               CASE WHEN c.relkind IN ('r', 'p') AND c.reltuples >= 0 THEN c.reltuples::bigint END AS linhas_estimadas,
               has_any_column_privilege(c.oid, 'SELECT') AS visivel
        FROM pg_class c WHERE c.oid = to_regclass(%s)""", (tabela,))
    if not info or not info[0]["visivel"]:
        raise ErroConsulta(f"tabela {tabela} não existe ou não está liberada; listar_tabelas mostra as disponíveis")
    oid = info[0]["oid"]
    colunas = _ler("""
        SELECT a.attname AS coluna, format_type(a.atttypid, a.atttypmod) AS tipo, col_description(a.attrelid, a.attnum) AS descricao,
               has_column_privilege(a.attrelid, a.attnum, 'SELECT') AS visivel, a.attnotnull AS obrigatoria
        FROM pg_attribute a WHERE a.attrelid = %s::oid AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum""", (oid,))
    restricoes = _ler("""
        SELECT con.contype::text AS tipo, pg_get_constraintdef(con.oid) AS definicao
        FROM pg_constraint con WHERE con.conrelid = %s::oid AND con.contype IN ('p', 'u', 'f') ORDER BY con.contype""", (oid,))
    indices = _ler("""SELECT am.amname AS metodo, pg_get_indexdef(i.indexrelid) AS definicao
                      FROM pg_index i JOIN pg_class ic ON ic.oid = i.indexrelid JOIN pg_am am ON am.oid = ic.relam
                      WHERE i.indrelid = %s::oid ORDER BY 1""", (oid,))
    # Não dá para usar public.geometry_columns: ela só mostra tabelas com permissão de TABELA, e este papel tem permissão por coluna.
    # Tipo e SRID saem do modificador da própria coluna (geometry(MultiPolygon,4674)); sem modificador: Geometry e SRID 0.
    geoms = _ler("""SELECT a.attname AS coluna, t.typname AS tipo_coluna, postgis_typmod_type(a.atttypmod) AS tipo,
                           postgis_typmod_srid(a.atttypmod) AS srid
                    FROM pg_attribute a JOIN pg_type t ON t.oid = a.atttypid
                    WHERE a.attrelid = %s::oid AND t.typname IN ('geometry', 'geography') AND a.attnum > 0 AND NOT a.attisdropped
                      AND has_column_privilege(a.attrelid, a.attnum, 'SELECT')""", (oid,))
    dataset = _ler("""SELECT d.nome, f.nome AS fonte, (SELECT max(coletado_em) FROM catalogo.coletas c WHERE c.dataset = d.schema_tabela) AS ultima_coleta,
                             d.data_importacao
                      FROM catalogo.datasets d LEFT JOIN dim.fontes f USING (id_fonte) WHERE d.schema_tabela = %s""", (tabela,))
    visiveis = [c for c in colunas if c["visivel"]]
    ocultas = [c["coluna"] for c in colunas if not c["visivel"]]
    nomes = {"p": "chave primária", "u": "única", "f": "chave estrangeira"}
    saida = {
        "tabela": tabela, "descricao": info[0]["descricao"], "linhas_estimadas_todas_versoes": info[0]["linhas_estimadas"],
        "versionada": any(c["coluna"] == "vigente_ate" for c in colunas),
        # compacto: "obrigatoria" só aparece quando é true; índice sem o "CREATE INDEX ... ON tabela" repetido
        "colunas": [{k: _valor(v) for k, v in c.items() if k != "visivel" and v is not None and v is not False} for c in visiveis],
        "chaves": [{"tipo": nomes[r["tipo"]], "definicao": r["definicao"]} for r in restricoes],
        "indices": [re.sub(r"^CREATE (UNIQUE )?INDEX (\S+) ON \S+ USING ", lambda m: f"{m.group(2)}: {(m.group(1) or '').lower()}",
                           r["definicao"]) for r in indices],
        "geometria": geoms,
    }
    if dataset:
        # fonte sem coleta registrada (carga por importação, como o SIDRA): vale a data de importação, não "nunca coletado"
        saida["dataset"] = {k: _valor(v) for k, v in dataset[0].items()
                            if v is not None and not (k == "data_importacao" and dataset[0]["ultima_coleta"])}
    if ocultas:
        # Duas razões, que a IA precisa distinguir: dado pessoal (nunca será liberado aqui) ou coluna nova que o administrador
        # ainda não liberou (as permissões são por coluna e falham fechadas: servicos/consulta_ia/scripts/gerar_permissoes.py).
        declaradas = _pessoais().get(tabela, set())
        pessoais = [c for c in ocultas if c in declaradas]
        novas = [c for c in ocultas if c not in declaradas]
        saida["colunas_ocultas"] = {}
        if pessoais:
            saida["colunas_ocultas"]["dado_pessoal"] = {
                "colunas": pessoais, "motivo": "dado pessoal (LGPD): não liberado para este acesso. A descrição da tabela pode citá-las; "
                                               "elas existem, mas não podem ser lidas por aqui (e SELECT * falha nesta tabela)."}
        if novas:
            saida["colunas_ocultas"]["ainda_nao_liberadas"] = {
                "colunas": novas, "motivo": "coluna ainda não liberada para este acesso (provavelmente nova): não é dado pessoal declarado; "
                                            "o administrador do banco precisa regenerar as permissões."}
    if saida["versionada"]:
        saida["versoes"] = ("Espelho versionado: retrato atual = vigente_ate IS NULL; retrato na data D = vigente_desde <= D AND "
                            "(vigente_ate IS NULL OR vigente_ate > D).")
        if tabela in _retencao():
            saida["retencao"] = _retencao()[tabela]
    registrar("descrever_tabela", {"tabela": tabela}, inicio, True)
    return saida


# --------------------------------------------------------------------------------------------------------------------------------------
# documentação

PASTAS_PULADAS = {".git", "bruto", "processado", "segredo", "projetos", "_dump", "node_modules", "__pycache__", ".venv", "logs"}


def _documentos():
    """Documentos que a IA pode ler. Antes era um glob de **/LEIAME_*.md, que entrava em bruto/ (milhares de arquivos de dado) e custava
    ~1,5 s em TODA chamada (log da rodada 1, 03/12/2026). Agora: os.walk sem descer nas pastas de dado, e o índice fica guardado 5 min."""
    def montar():
        doc = CFG["documentacao"]
        achados = [f for f in doc["raiz_arquivos"] if (RAIZ / f).is_file()]
        for pasta, subpastas, arquivos in os.walk(RAIZ):
            subpastas[:] = sorted(d for d in subpastas if d not in PASTAS_PULADAS and not d.startswith("."))
            for a in sorted(arquivos):
                if fnmatch.fnmatch(a, Path(doc["padrao_leiame"]).name):
                    achados.append((Path(pasta) / a).relative_to(RAIZ).as_posix())
        saida = []
        for rel in achados:
            if not any(fnmatch.fnmatch(rel, padrao) for padrao in doc["excluir"]) and rel not in saida:
                saida.append(rel)
        return saida
    return _cache("documentos", 300, montar)


def _secoes(texto):
    """Seções de um markdown: (título, nível, início, fim). O texto antes do primeiro título é a seção "(início)"."""
    # Bloco de código cercado (```) não tem título: "# a partir de D:\..." num bloco powershell virava um H1 que engolia o resto do
    # documento (rodada 3, 04/12/2026). Os blocos são trocados por espaços do mesmo tamanho antes de procurar os títulos.
    sem_codigo = re.sub(r"^```.*?^```[^\n]*$", lambda m: re.sub(r"[^\n]", " ", m.group(0)), texto, flags=re.M | re.S)
    marcas = [(m.group(2).strip(), len(m.group(1)), m.start()) for m in re.finditer(r"^(#{1,4})\s+(.+)$", sem_codigo, re.M)]
    secoes = []
    if not marcas or marcas[0][2] > 0:
        secoes.append(("(início)", 0, 0, marcas[0][2] if marcas else len(texto)))
    for i, (titulo, nivel, ini) in enumerate(marcas):
        fim = next((m[2] for m in marcas[i + 1:] if m[1] <= nivel), len(texto))
        secoes.append((titulo, nivel, ini, fim))
    return secoes


def ler_documentacao(nome=None, secao=None):
    inicio = time.monotonic()
    docs = _documentos()
    if not nome:
        registrar("ler_documentacao", {"nome": None}, inicio, True)
        return {"documentos": docs, "nota": "Passe o caminho (ou parte dele, ex.: 'sicar', 'fontes/ibge/sidra') para ler um documento."}
    termo = nome.strip().lower().replace("\\", "/")
    exato = [d for d in docs if d.lower() == termo]
    candidatos = exato or [d for d in docs if termo in d.lower()]
    if len(candidatos) != 1:
        registrar("ler_documentacao", {"nome": nome}, inicio, False, "ambíguo ou inexistente")
        if not candidatos:
            raise ErroConsulta(f"nenhum documento com '{nome}'. Disponíveis: {', '.join(docs)}")
        raise ErroConsulta(f"'{nome}' combina com mais de um documento; escolha um: {', '.join(candidatos)}")
    texto = (RAIZ / candidatos[0]).read_text(encoding="utf-8")
    maximo = CFG["documentacao"]["caracteres_maximo"]
    inteiro = CFG["documentacao"]["inteiro_ate"]
    secoes = _secoes(texto)
    args = {"nome": candidatos[0], "secao": secao}
    if secao:
        # uma seção (com as subseções): por título, parte dele, ou número do sumário
        alvo = str(secao).strip().lower()
        escolhidas = ([secoes[int(alvo) - 1]] if alvo.isdigit() and 0 < int(alvo) <= len(secoes)
                      else [x for x in secoes if alvo in x[0].lower()])
        if not escolhidas:
            registrar("ler_documentacao", args, inicio, False, "seção inexistente")
            raise ErroConsulta(f"seção '{secao}' não existe em {candidatos[0]}. Seções: "
                               + "; ".join(f"{i + 1}. {x[0]}" for i, x in enumerate(secoes)))
        titulo, _, ini, fim = escolhidas[0]
        trecho = texto[ini:fim]
        registrar("ler_documentacao", args, inicio, True)
        return {"documento": candidatos[0], "secao": titulo,
                "texto": trecho[:maximo] + ("\n… [cortado]" if len(trecho) > maximo else "")}
    if len(texto) <= inteiro:
        registrar("ler_documentacao", args, inicio, True)
        return {"documento": candidatos[0], "texto": texto}
    # Documento longo: a introdução e o sumário. Os LEIAMEs misturam o que serve para consultar (colunas, chave, cobertura, limitações)
    # com o histórico de manutenção (cargas antigas, incidentes); a IA escolhe o que ler e não gasta contexto com o resto.
    intro = texto[: secoes[1][2]] if len(secoes) > 1 else texto[:inteiro]
    registrar("ler_documentacao", args, inicio, True)
    return {"documento": candidatos[0], "caracteres": len(texto),
            "inicio": intro[:inteiro],
            "sumario": [{"n": i + 1, "secao": ("  " * max(x[1] - 2, 0)) + x[0], "caracteres": x[3] - x[2]} for i, x in enumerate(secoes)],
            "nota": "Documento longo: veio só o início e o sumário. Leia o que precisa com secao (título, parte dele ou o número n)."}


# --------------------------------------------------------------------------------------------------------------------------------------
# consultar

def _relacoes(plano):
    """Tabelas lidas pela consulta, a partir do plano do EXPLAIN (views já aparecem expandidas nas tabelas de verdade)."""
    achadas = set()

    def andar(no):
        if isinstance(no, dict):
            if "Relation Name" in no and "Schema" in no:
                achadas.add(f"{no['Schema']}.{no['Relation Name']}")
            for v in no.values():
                andar(v)
        elif isinstance(no, list):
            for v in no:
                andar(v)
    andar(plano)
    return sorted(achadas)


def _expr_geometria(coluna, geography):
    c = sql.SQL("_q.{}").format(sql.Identifier(coluna))
    g = sql.SQL("{}::geometry").format(c) if geography else c
    geo = c if geography else sql.SQL("{}::geography").format(c)
    area = sql.SQL("round((ST_Area({geo}) / 10000)::numeric, 2)").format(geo=geo)
    comp = sql.SQL("round((ST_Length({geo}) / 1000)::numeric, 3)").format(geo=geo)
    if not geography:  # geography só para SRID geográfico conhecido; outros SRIDs ficam sem área
        area = sql.SQL("CASE WHEN ST_SRID({c}) IN (4674, 4326) THEN {a} END").format(c=c, a=area)
        comp = sql.SQL("CASE WHEN ST_SRID({c}) IN (4674, 4326) THEN {a} END").format(c=c, a=comp)
    return sql.SQL(
        "CASE WHEN {c} IS NULL THEN NULL ELSE jsonb_build_object("
        "'tipo', GeometryType({g}), 'srid', ST_SRID({g}), 'n_vertices', ST_NPoints({g}), "
        "'area_ha', CASE WHEN ST_Dimension({g}) = 2 THEN {area} END, "
        "'comprimento_km', CASE WHEN ST_Dimension({g}) = 1 THEN {comp} END, "
        "'centroide', ST_AsText(ST_Centroid({g}), 6)) END AS {nome}"
    ).format(c=c, g=g, area=area, comp=comp, nome=sql.Identifier(coluna))


def _avisos(texto, tabelas, versionadas):
    avisos = []
    sem_filtro = [t for t in tabelas if t in versionadas]
    if sem_filtro and not re.search(r"vigente_(ate|desde)", texto, re.I) and not any(t.split(".")[1].startswith("v_") for t in tabelas):
        avisos.append(f"A consulta lê tabela(s) versionada(s) ({', '.join(sem_filtro)}) sem filtrar a versão: conta vigentes E fechadas. "
                      "Para o retrato atual use vigente_ate IS NULL.")
    if re.search(r"st_area\s*\(", texto, re.I) and not re.search(r"geography|st_transform", texto, re.I):
        avisos.append("ST_Area em EPSG:4674 dá graus², não m². Use ST_Area(geom::geography) / 10000 para hectares.")
    return avisos


def consultar(consulta, limite=None):
    """Roda um SELECT somente leitura e devolve colunas, linhas, proveniência e avisos."""
    inicio = time.monotonic()
    texto = (consulta or "").strip().rstrip(";").strip()
    pedido = int(limite or LIM["linhas_padrao"])
    limite = max(1, min(pedido, LIM["linhas_maximo"]))
    ajuste = [f"limite pedido ({pedido}) ajustado para {limite} (aceito: 1 a {LIM['linhas_maximo']})."] if pedido != limite else []
    args = {"sql": texto, "limite": limite}
    if not texto:
        raise ErroConsulta("consulta vazia")
    # o SQL vai com parâmetro (LIMIT %s): '%' do usuário (LIKE 'a%') precisa virar '%%' para o psycopg
    corpo = sql.SQL(texto.replace("%", "%%"))
    try:
        with conectar() as conn, conn.cursor() as cur:
            _abrir(cur)
            cur.execute("SELECT oid, typname FROM pg_type WHERE typname IN ('geometry', 'geography')")
            tipos_geo = {oid: nome for oid, nome in cur.fetchall()}
            # 1) forma das colunas (LIMIT 0 não lê dado)
            cur.execute(sql.SQL("SELECT * FROM ({}) AS _q LIMIT %s").format(corpo), (0,))
            nomes = [d.name for d in cur.description]
            repetidas = sorted({n for n in nomes if nomes.count(n) > 1})
            if repetidas:
                raise ErroConsulta(f"colunas com o mesmo nome no resultado ({', '.join(repetidas)}): dê apelidos com AS")
            selecao = sql.SQL(", ").join(
                _expr_geometria(d.name, tipos_geo[d.type_code] == "geography") if d.type_code in tipos_geo
                else sql.SQL("_q.{}").format(sql.Identifier(d.name)) for d in cur.description)
            final = sql.SQL("SELECT {sel} FROM ({corpo}) AS _q LIMIT %s").format(sel=selecao, corpo=corpo)
            # 2) custo estimado e tabelas lidas
            cur.execute(sql.SQL("EXPLAIN (FORMAT JSON, VERBOSE) ") + final, (limite + 1,))
            plano = cur.fetchone()[0]
            custo = plano[0]["Plan"]["Total Cost"]
            # O plano cita as PARTIÇÕES (tabular.sidra_valor_t202...), que não estão no catálogo: sobe para a tabela-mãe (rodada 2, 03/12)
            cur.execute("SELECT DISTINCT coalesce(pg_partition_root(to_regclass(t))::regclass::text, t) FROM unnest(%s::text[]) AS t ORDER BY 1",
                        (_relacoes(plano),))
            tabelas = [r[0] for r in cur.fetchall()]
            if custo > LIM["custo_maximo"]:
                raise ErroConsulta(
                    f"consulta recusada: custo estimado {custo:,.0f} passa do limite {LIM['custo_maximo']:,.0f}. "
                    "Filtre antes por id_estado/id_municipio/id_bioma, use ST_Intersects (índice espacial) antes de ST_Intersection, "
                    "agregue no banco, ou divida em partes (por UF).")
            # 3) execução
            cur.execute(final, (limite + 1,))
            linhas = cur.fetchmany(limite + 1)
            mais = len(linhas) > limite
            linhas = [[_valor(v) for v in l] for l in linhas[:limite]]
            # proveniência das tabelas lidas
            cur.execute("""SELECT t AS tabela, d.nome AS dataset, f.nome AS fonte,
                                  (SELECT max(coletado_em) FROM catalogo.coletas c WHERE c.dataset = t) AS ultima_coleta, d.data_importacao,
                                  EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = to_regclass(t) AND a.attname = 'vigente_ate') AS versionada
                           FROM unnest(%s::text[]) AS t
                           LEFT JOIN catalogo.datasets d ON d.schema_tabela = t LEFT JOIN dim.fontes f USING (id_fonte)""", (tabelas,))
            prov = [dict(zip([d.name for d in cur.description], r)) for r in cur.fetchall()]
            conn.rollback()
    except ErroConsulta as e:
        registrar("consultar", args, inicio, False, str(e))
        raise
    except psycopg.errors.QueryCanceled as e:
        msg = MSG_TEMPO.format(LIM["tempo_maximo_s"])
        registrar("consultar", args, inicio, False, msg)
        raise ErroConsulta(msg) from e
    except psycopg.errors.InsufficientPrivilege as e:
        msg = (f"sem permissão ({e.diag.message_primary}). A consulta usa coluna oculta (dado pessoal) ou tabela fora dos schemas liberados: "
               "descrever_tabela mostra as colunas disponíveis. Com coluna oculta, liste as colunas (SELECT * não funciona nessa tabela).")
        registrar("consultar", args, inicio, False, msg)
        raise ErroConsulta(msg) from e
    except psycopg.errors.ReadOnlySqlTransaction as e:
        registrar("consultar", args, inicio, False, "escrita")
        raise ErroConsulta("este acesso é somente leitura: só SELECT/WITH.") from e
    except psycopg.Error as e:
        texto_erro = str(e.diag.message_primary or e)
        if "cannot insert multiple commands" in texto_erro or (e.sqlstate == "42601" and 'at or near ";"' in texto_erro):
            msg = "um comando por chamada: envie só um SELECT (ou WITH ... SELECT), sem ';' separando comandos. Para várias perguntas, faça várias chamadas."
        elif "InterruptedException" in texto_erro:
            # o statement_timeout interrompe o GEOS no meio de um ST_Intersection/ST_Union: chega como erro do GEOS, não como QueryCanceled
            msg = MSG_TEMPO.format(LIM["tempo_maximo_s"])
        elif "TopologyException" in texto_erro:
            msg = (f"geometria inválida na fonte ({texto_erro[:160]}). Em ST_Intersection/ST_Union use "
                   "CASE WHEN ST_IsValid(geom) THEN geom ELSE ST_MakeValid(geom) END no lugar de geom.")
        else:
            msg = f"erro do PostgreSQL: {texto_erro}" + (f" (dica: {e.diag.message_hint})" if e.diag.message_hint else "")
        registrar("consultar", args, inicio, False, msg)
        raise ErroConsulta(msg) from e
    versionadas = {p["tabela"] for p in prov if p["versionada"]}
    saida = {
        "colunas": nomes, "linhas": linhas, "n_linhas": len(linhas), "ha_mais_linhas": mais,
        "custo_estimado": round(custo), "tempo_ms": round((time.monotonic() - inicio) * 1000),
        "proveniencia": [{k: _valor(v) for k, v in p.items()
                          if v is not None and k != "versionada" and not (k == "data_importacao" and p["ultima_coleta"])} for p in prov],
        "avisos": ajuste + _avisos(texto, tabelas, versionadas) + ([f"Resultado cortado em {limite} linhas: agregue ou filtre."] if mais else []),
        "sql": texto,
    }
    registrar("consultar", args, inicio, True, extra={"n_linhas": len(linhas), "custo": round(custo), "tabelas": tabelas})
    return saida
