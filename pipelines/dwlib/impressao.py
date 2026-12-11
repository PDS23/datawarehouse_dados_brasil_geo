"""Leitura LEVE do estado de uma camada WFS, para decidir se vale baixar.

Regra (decidida em 2026-12-01): antes de baixar uma fonte, o pipeline le o estado atual da fonte e o estado do banco; se forem iguais, nao baixa nada e segue para a proxima.
O estado da fonte e uma IMPRESSAO: numero de feicoes + md5 dos atributos (sem geometria, so alguns campos, ordenados por uma chave). Fica gravada em catalogo.coletas.edicao
('imp:<n>:<md5>') a cada coleta. Limite conhecido: mudanca SO de geometria, sem mudanca de atributo, nao muda a impressao; por isso a coleta completa e refeita se a ultima tem mais
de `reverificar_dias` (padrao 30) ou com --forcar.
"""
import hashlib
import json
from datetime import datetime, timezone


def impressao(sessao, url, camada, campos, ordem, cql=None, pagina=5000, timeout=600, extra=None):
    """(n, md5) da camada WFS: pagina por pagina, so os `campos`, ordenada por `ordem` (campo estavel da camada)."""
    base = {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": camada, "outputFormat": "application/json",
            "propertyName": ",".join(campos), "sortBy": ordem}
    if cql:
        base["CQL_FILTER"] = cql
    if extra:
        base.update(extra)
    h = hashlib.md5()
    n, inicio = 0, 0
    while True:
        r = sessao.get(url, params={**base, "count": pagina, "startIndex": inicio}, timeout=timeout)
        r.raise_for_status()
        lote = r.json()["features"]
        for f in lote:
            h.update(json.dumps(f["properties"], sort_keys=True, ensure_ascii=False, default=str).encode("utf-8"))
            h.update(b"\n")
        n += len(lote)
        if len(lote) < pagina:
            break
        inicio += pagina
    return n, h.hexdigest()


def texto(n, md5, camada=None):
    return f"imp:{n}:{md5}" + (f":{camada}" if camada else "")


def decidir(conn, tabela, recorte, atual, reverificar_dias=30, forcar=False, filtro_sql=None):
    """(pular, motivo). Pula se a impressao da fonte e igual a da ultima coleta, o banco ainda tem esse numero de feicoes vigentes e a ultima coleta e recente.
    `filtro_sql` (alias nenhum, ex.: "camada_origem = 'poligonos'") limita a contagem do banco quando a fonte so cobre parte da tabela."""
    if forcar:
        return False, "--forcar"
    with conn.cursor() as cur:
        cur.execute("SELECT edicao, coletado_em FROM catalogo.coletas WHERE dataset = %s AND recorte = %s AND edicao LIKE 'imp:%%' ORDER BY coletado_em DESC LIMIT 1", (tabela, recorte))
        r = cur.fetchone()
        if not r:
            return False, "sem coleta anterior com impressao"
        ultima, quando = r
        cur.execute(f"SELECT count(*) FROM {tabela} WHERE vigente_ate IS NULL" + (f" AND {filtro_sql}" if filtro_sql else ""))
        vigentes = cur.fetchone()[0]
    conn.rollback()
    n_fonte = int(atual.split(":")[1])
    if ultima != atual:
        return False, f"a fonte mudou (impressao diferente da coleta de {quando:%Y-%m-%d})"
    if vigentes != n_fonte:
        return False, f"o banco tem {vigentes} vigentes e a fonte {n_fonte}"
    idade = (datetime.now(timezone.utc) - quando).days
    if idade >= reverificar_dias:
        return False, f"ultima coleta completa ha {idade} dias (>= {reverificar_dias}): refaz a leitura inteira para pegar mudanca so de geometria"
    return True, f"fonte igual ao banco ({n_fonte} feicoes, coleta de {quando:%Y-%m-%d})"
