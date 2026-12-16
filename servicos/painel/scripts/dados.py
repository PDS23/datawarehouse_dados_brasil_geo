"""Leituras do painel: o que vem do banco (catálogo das fontes) e do disco (backups e espaço). Só leitura."""
import hashlib
import re
import shutil
import zlib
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


def testes_restauracao(conn):
    """O teste de restauração mais recente de cada backup (catalogo.testes_restauracao), por nome do backup. Vazio se a tabela ainda não existe."""
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""SELECT DISTINCT ON (backup) backup, ok, concluido_em, duracao_min, detalhe
                            FROM catalogo.testes_restauracao ORDER BY backup, iniciado_em DESC""")
            return {r["backup"]: r for r in cur.fetchall()}
    except (psycopg.errors.UndefinedTable, psycopg.errors.InsufficientPrivilege):
        conn.rollback()
        return {}


def _codigo(raiz: Path):
    """Ramo e commit do código, lidos direto de .git (o contêiner não tem o git). Sem .git, devolve None."""
    git = Path(raiz) / ".git"
    try:
        cabeca = (git / "HEAD").read_text().strip()
        if cabeca.startswith("ref: "):
            ref = cabeca[5:]
            ramo = ref.rsplit("/", 1)[-1]
            arq = git / ref
            if arq.is_file():
                sha = arq.read_text().strip()
            else:
                sha = next((l.split()[0] for l in (git / "packed-refs").read_text().splitlines() if l.endswith(" " + ref)), "")
        else:
            ramo, sha = "(solto)", cabeca
    except OSError:
        return None
    if not sha:
        return None
    assunto = ""
    obj = git / "objects" / sha[:2] / sha[2:]
    try:
        texto = zlib.decompress(obj.read_bytes()).decode("utf-8", "replace")
        assunto = texto.split("\n\n", 1)[1].splitlines()[0]
    except (OSError, zlib.error, IndexError):
        pass            # objeto empacotado: só mostra o código do commit
    return {"ramo": ramo, "commit": sha[:7], "assunto": assunto}


def _hash_migracao(arq: Path):
    """Mesmo cálculo de db/manutencao/migrar_esquema.ps1: SHA-256 do texto sem BOM e com fim de linha LF."""
    texto = arq.read_text(encoding="utf-8").lstrip("\ufeff").replace("\r\n", "\n")
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def sistema(conn, raiz):
    """Versão do código, do banco e do esquema (migrações aplicadas e pendentes), e o último teste de restauração que deu certo. Só leitura."""
    raiz = Path(raiz)
    r = {"codigo": _codigo(raiz), "migracoes": [], "controle_iniciado": False, "versao_postgres": "", "versao_postgis": "", "teste": None}
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT split_part(version(), ' on ', 1) AS pg")
        r["versao_postgres"] = cur.fetchone()["pg"]
        try:
            cur.execute("SELECT postgis_version() AS v")
            r["versao_postgis"] = cur.fetchone()["v"].split(" ")[0]
        except psycopg.Error:
            conn.rollback()
    aplicadas = {}
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT arquivo, hash, aplicada_em, marcada_sem_rodar FROM catalogo.migracoes")
            aplicadas = {x["arquivo"]: x for x in cur.fetchall()}
        r["controle_iniciado"] = True
    except (psycopg.errors.UndefinedTable, psycopg.errors.InsufficientPrivilege):
        conn.rollback()
    pasta = raiz / "db" / "migracoes"
    arquivos = sorted(pasta.glob("[0-9][0-9][0-9][0-9]_*.sql")) if pasta.is_dir() else []
    for a in arquivos:
        ap = aplicadas.get(a.name)
        if ap is None:
            estado = "pendente"
        elif ap["hash"] != _hash_migracao(a):
            estado = "alterada"
        else:
            estado = "aplicada"
        r["migracoes"].append({"arquivo": a.name, "estado": estado, "aplicada_em": ap["aplicada_em"] if ap else None, "marcada": bool(ap and ap["marcada_sem_rodar"])})
    r["pendentes"] = sum(1 for m in r["migracoes"] if m["estado"] == "pendente")
    r["teste"] = ultimo_teste_bom(conn)
    return r


def ultimo_teste_bom(conn):
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT backup, concluido_em FROM catalogo.testes_restauracao WHERE ok ORDER BY iniciado_em DESC LIMIT 1")
            return cur.fetchone()
    except (psycopg.errors.UndefinedTable, psycopg.errors.InsufficientPrivilege):
        conn.rollback()
        return None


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


# ---- tarefas (fase 3): o painel só pede; quem executa é o executor ---------------------------------------------------------------------------------------------------

STATUS_TAREFA = {"pendente": ("Na fila", "neutro"), "rodando": ("Rodando", "atencao"), "ok": ("Concluída", "ok"), "falhou": ("Falhou", "erro"), "cancelada": ("Cancelada", "neutro")}
TIPOS_TAREFA = {"atualizar_fonte": "Atualizar fonte", "atualizar_agendadas": "Atualizar fontes agendadas", "backup": "Backup",
                "verificar_fonte": "Comparar fonte com a origem", "verificar_fontes": "Comparar as fontes com a origem",
                "retencao": "Retenção de versões antigas"}


def executor(conn):
    """(vivo, visto_em): o executor grava um batimento a cada ~5 s; parado há mais de 30 s = não está rodando."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT visto_em, now() - visto_em < interval '30 seconds' AS vivo FROM catalogo.executor_estado WHERE id = 1")
        r = cur.fetchone()
    return (bool(r and r["vivo"]), r["visto_em"] if r else None)


def tarefas(conn, limite=40):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT t.*, r.nome AS fonte_nome FROM catalogo.tarefas t LEFT JOIN catalogo.fontes_registro r ON r.id = t.fonte
                        ORDER BY t.id DESC LIMIT %s""", (limite,))
        return cur.fetchall()


def tarefa(conn, id_, ultimas=400):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT t.*, r.nome AS fonte_nome FROM catalogo.tarefas t LEFT JOIN catalogo.fontes_registro r ON r.id = t.fonte WHERE t.id = %s""", (id_,))
        t = cur.fetchone()
        if t is None:
            return None, [], 0
        cur.execute("SELECT count(*) AS n FROM catalogo.tarefas_log WHERE tarefa = %s", (id_,))
        total = cur.fetchone()["n"]
        cur.execute("""SELECT em, linha FROM (SELECT seq, em, linha FROM catalogo.tarefas_log WHERE tarefa = %s ORDER BY seq DESC LIMIT %s) x ORDER BY seq""", (id_, ultimas))
        linhas = cur.fetchall()
    return t, linhas, total


def agendadas(conn):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT fonte, nome, orgao FROM catalogo.v_estado_fontes WHERE ativa AND na_agenda AND modo_de_carga = 'completa' ORDER BY nome""")
        return cur.fetchall()


def verificaveis(conn):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT e.fonte, e.nome, e.orgao FROM catalogo.v_estado_fontes e JOIN catalogo.fontes_registro r ON r.id = e.fonte
                        WHERE e.ativa AND r.verificavel ORDER BY e.nome""")
        return cur.fetchall()


def ultima_comparacao(conn, fonte_id):
    """A tarefa de comparação mais recente que incluiu esta fonte (individual ou de todas), para a página da fonte."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT id, tipo, status, finalizada_em, solicitada_por FROM catalogo.tarefas
                        WHERE (tipo = 'verificar_fonte' AND fonte = %s) OR tipo = 'verificar_fontes'
                        ORDER BY id DESC LIMIT 1""", (fonte_id,))
        return cur.fetchone()


def duracao_media_min(conn, tabelas):
    if not tabelas:
        return None
    with conn.cursor() as cur:
        cur.execute("""SELECT avg(extract(epoch FROM finalizada_em - iniciada_em)) / 60 FROM catalogo.cargas
                        WHERE status = 'ok' AND finalizada_em IS NOT NULL AND dataset = ANY (%s)""", (tabelas,))
        v = cur.fetchone()[0]
    return None if v is None else float(v)


def tarefas_por_ids(conn, ids):
    """As tarefas pedidas (na ordem em que foram pedidas), para a tela de andamento da instalação."""
    if not ids:
        return []
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT t.*, r.nome AS fonte_nome FROM catalogo.tarefas t LEFT JOIN catalogo.fontes_registro r ON r.id = t.fonte
                        WHERE t.id = ANY (%s) ORDER BY t.id""", (list(ids),))
        return cur.fetchall()


def pedidos_de_carga(conn):
    """Quantas vezes alguém pediu para carregar ou atualizar uma fonte pelo painel (zero = instalação recém-feita)."""
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM catalogo.tarefas WHERE tipo = 'atualizar_fonte'")
        return cur.fetchone()[0]


def solicitar(conn, tipo, fonte=None, simular=False, etiqueta=None, ativar=False):
    """Pede a tarefa pela função do banco (que valida e registra quem pediu). Devolve (id, erro)."""
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT catalogo.solicitar_tarefa(%s, %s, %s, %s, %s)", (tipo, fonte, simular, etiqueta or None, ativar))
            novo = cur.fetchone()[0]
        conn.commit()
        return novo, None
    except psycopg.errors.RaiseException as e:
        conn.rollback()
        return None, str(e).splitlines()[0]
    except psycopg.errors.CheckViolation:
        conn.rollback()
        return None, "pedido inválido (confira a etiqueta: só letras, números e hífen, até 30)"


def cancelar(conn, id_):
    with conn.cursor() as cur:
        cur.execute("SELECT catalogo.cancelar_tarefa(%s)", (id_,))
        ok = cur.fetchone()[0]
    conn.commit()
    return ok


# ---- agenda e configuração (fase 4) ----------------------------------------------------------------------------------------------------------------------------------

DIAS_SEMANA = [(1, "Seg"), (2, "Ter"), (3, "Qua"), (4, "Qui"), (5, "Sex"), (6, "Sáb"), (7, "Dom")]


def agenda(conn):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM catalogo.v_agenda ORDER BY hora, id")
        return cur.fetchall()


def configuracao(conn):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM catalogo.configuracao ORDER BY chave")
        return cur.fetchall()


def alterar_agenda(conn, id_, ativo, dias, hora, a_cada, recuperar):
    """Devolve None se salvou, ou a mensagem do banco."""
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT catalogo.alterar_agenda(%s, %s, %s::smallint[], %s::time, %s, %s)", (id_, ativo, dias, hora, a_cada, recuperar))
        conn.commit()
        return None
    except psycopg.errors.RaiseException as e:
        conn.rollback()
        return str(e).splitlines()[0]
    except (psycopg.errors.DataError, psycopg.errors.InvalidDatetimeFormat):
        conn.rollback()
        return "valor inválido (confira a hora no formato HH:MM)"


def alterar_configuracao(conn, chave, valor):
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT catalogo.alterar_configuracao(%s, %s)", (chave, valor))
        conn.commit()
        return None
    except psycopg.errors.RaiseException as e:
        conn.rollback()
        return str(e).splitlines()[0]
