"""Leituras do painel: o que vem do banco (catálogo das fontes) e do disco (backups e espaço). Só leitura."""
import re
import shutil
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

SITUACOES = {
    "em_dia": ("Em dia", "ok"),
    "atrasada": ("Atrasada", "atencao"),
    "falhou": ("Falhou", "erro"),
    "sem_agenda": ("Sem agenda", "neutro"),
    "desativada": ("Desativada", "neutro"),
    "nao_instalada": ("Não instalada", "neutro"),
    "ativada_sem_dado": ("Ativada, sem dado", "atencao"),
    "bloqueada": ("Bloqueada na fonte", "erro"),
    "raster_em_disco": ("Raster em disco", "neutro"),
}
# ordem em que as situações aparecem no resumo: o que pede atenção primeiro
ORDEM_SITUACOES = ["falhou", "atrasada", "ativada_sem_dado", "em_dia", "sem_agenda", "desativada", "bloqueada", "nao_instalada", "raster_em_disco"]


def estado_fontes(conn):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM catalogo.v_estado_fontes ORDER BY grupo, nome")
        return cur.fetchall()


def resumo(fontes):
    contagem = {}
    for f in fontes:
        contagem[f["situacao"]] = contagem.get(f["situacao"], 0) + 1
    return [(s, SITUACOES[s][0], SITUACOES[s][1], contagem[s]) for s in ORDEM_SITUACOES if s in contagem]


def fonte(conn, id_):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM catalogo.v_estado_fontes WHERE fonte = %s", (id_,))
        estado = cur.fetchone()
        if estado is None:
            return None
        cur.execute("SELECT * FROM catalogo.fontes_registro WHERE id = %s", (id_,))
        registro = cur.fetchone()
        cur.execute("""SELECT dataset, iniciada_em, finalizada_em, origem, status, motivo
                         FROM catalogo.tentativas_fonte WHERE dataset = ANY (%s) ORDER BY iniciada_em DESC LIMIT 12""", (estado["tabelas"],))
        tentativas = cur.fetchall()
        cur.execute("""SELECT dataset, versao, criada_em, edicao, novos, versoes_novas, fechados, reabertos, linhas_vigentes
                         FROM catalogo.versoes_fonte WHERE dataset = ANY (%s) ORDER BY criada_em DESC LIMIT 8""", (estado["tabelas"],))
        versoes = cur.fetchall()
    return {"estado": estado, "registro": registro, "tentativas": tentativas, "versoes": versoes}


def banco(conn):
    """Tamanho do banco e das maiores tabelas (só catálogo do PostgreSQL: não lê o conteúdo das tabelas)."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT pg_database_size(current_database()) AS bytes")
        total = cur.fetchone()["bytes"]
        cur.execute("""SELECT n.nspname AS schema, sum(pg_total_relation_size(c.oid))::bigint AS bytes, count(*) AS tabelas
                         FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE c.relkind IN ('r', 'p') AND (n.nspname IN ('catalogo', 'dim', 'resultados', 'tabular', 'vetorial') OR n.nspname LIKE 'espaco\\_%')
                        GROUP BY 1 ORDER BY 2 DESC""")
        por_schema = cur.fetchall()
        cur.execute("""SELECT n.nspname AS schema, c.relname AS tabela, pg_total_relation_size(c.oid) AS bytes, greatest(c.reltuples, 0)::bigint AS linhas
                         FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE c.relkind IN ('r', 'p') AND (n.nspname IN ('catalogo', 'dim', 'resultados', 'tabular', 'vetorial') OR n.nspname LIKE 'espaco\\_%')
                        ORDER BY 3 DESC LIMIT 15""")
        maiores = cur.fetchall()
    return {"total": total, "por_schema": por_schema, "maiores": maiores}


_NOME_BACKUP = re.compile(r"^(\d{8}-\d{6})(?:-(.+?))?(\.parcial)?$")


def _manifesto(pasta: Path):
    """Lê só o MANIFESTO.txt (nunca o globals.sql, que tem hashes de senha)."""
    arq = pasta / "MANIFESTO.txt"
    if not arq.is_file():
        return {}
    dados = {}
    try:
        for linha in arq.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            if ":" in linha:
                k, v = linha.split(":", 1)
                dados[k.strip()] = v.strip()
    except OSError:
        return {}
    return dados


def backups(pasta):
    pasta = Path(pasta)
    if not pasta.is_dir():
        return None
    saida = []
    for d in pasta.iterdir():
        if not d.is_dir():
            continue
        m = _NOME_BACKUP.match(d.name)
        if not m:
            continue
        quando = datetime.strptime(m.group(1), "%Y%m%d-%H%M%S")
        man = _manifesto(d)
        completo = (d / "MANIFESTO.txt").is_file() and (d / "dump").is_dir() and not m.group(3)
        saida.append({
            "nome": d.name, "quando": quando, "etiqueta": m.group(2) or "", "parcial": bool(m.group(3)), "completo": completo,
            "tamanho_gb": man.get("tamanho_gb", ""), "duracao_min": man.get("duracao_min", ""),
        })
    saida.sort(key=lambda b: b["quando"], reverse=True)
    return saida


def disco(pasta):
    try:
        u = shutil.disk_usage(pasta)
    except OSError:
        return None
    return {"total": u.total, "usado": u.used, "livre": u.free, "pct": round(100 * u.used / u.total) if u.total else 0}


def autenticar(host, porta, banco_, usuario, senha):
    """Entra com o login do banco da pessoa. Devolve (ok, motivo). Só entra quem é membro de `administradores`."""
    try:
        with psycopg.connect(host=host, port=porta, dbname=banco_, user=usuario, password=senha, connect_timeout=5) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_has_role(current_user, 'administradores', 'MEMBER')")
                eh_admin = cur.fetchone()[0]
    except psycopg.errors.UndefinedObject:
        return False, "grupo_ausente"
    except psycopg.OperationalError:
        return False, "recusado"
    return (True, "") if eh_admin else (False, "sem_papel")
