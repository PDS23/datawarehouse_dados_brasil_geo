"""Executor das tarefas do painel de administração.

Roda num contêiner próprio, SEM porta publicada. Pega pedidos da fila (catalogo.tarefas), executa e grava o andamento e o log no banco. O painel
(contêiner exposto) só pede, pela função catalogo.solicitar_tarefa(); não executa nada e não guarda senha de serviço.

O que executa (nunca texto digitado por alguém):
  atualizar_fonte      o `comando` do manifesto da fonte (catalogo.fontes_registro) pelo lançador dwlib.rodar, como o contêiner etl faz;
  atualizar_agendadas  as fontes ativas e na agenda, uma por vez (uma que falha não derruba as outras);
  verificar_fonte(s)   o --verificar do pipeline: compara a fonte com o banco sem baixar a carga nem gravar (só as fontes com `verificar: true`);
  backup               servicos/painel/scripts/backup.py (pg_dump pela rede, papel `backup`); depois dele apaga os backups sem etiqueta além de
                       `backups_manter` (catalogo.configuracao) e, se o pedido veio da agenda, pula quando já há um backup recente;
  retencao             db/manutencao/limpar_versoes_fechadas.py (apaga as versões fechadas além do prazo de db/retencao.yaml; com simular, só relata).
Também dispara a AGENDA (catalogo.agenda): a cada ~20 s pede, pela função catalogo.disparar_agenda(), o que venceu; o pedido entra na mesma fila.
Depois de uma fonte que tem resultado derivado (DERIVADOS: a ponte PRODES x município depois do PRODES), roda o passo derivado, com ou sem --simular como a fonte.
Depois de uma atualização que gravou algo, fecha uma versão do banco (catalogo.fechar_versao_banco), como pipelines/atualizar_fontes.ps1.

Convive com a atualização agendada do Windows: as duas usam a mesma trava (infra/logs/atualizar_fontes.lock) e nunca rodam ao mesmo tempo.
Conecta como `etl` (pipelines) e usa BACKUP_PASSWORD só no backup.
"""
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backup  # noqa: E402

RAIZ = Path(os.environ.get("DW_RAIZ", "/app"))
TRAVA = RAIZ / "infra" / "logs" / "atualizar_fontes.lock"
PASTA_BACKUPS = os.environ.get("DW_PASTA_BACKUPS", "/backups")
PG = {"host": os.environ.get("PGHOST", "postgis"), "port": int(os.environ.get("PGPORT", "5432")), "dbname": os.environ.get("PGDATABASE", "data_warehouse")}
MAX_LINHAS = 20000
# resultados derivados que acompanham uma fonte: depois dela (ok), o mesmo comando com o mesmo --simular. Como em pipelines/atualizar_fontes.ps1.
DERIVADOS = {"prodes_desmatamento": [("Ponte PRODES x município", "analises/ponte_prodes_municipio/scripts/atualizar_ponte_municipio.py")]}
LIMITE_FONTE_SEGUNDOS = 6 * 3600
INICIADO = datetime.now().astimezone()


def conectar():
    return psycopg.connect(**PG, user="etl", password=os.environ["ETL_PASSWORD"], autocommit=True, connect_timeout=10)


class Log:
    """Acumula linhas e grava em catalogo.tarefas_log em lotes (a tela do painel lê dali)."""

    def __init__(self, conn, tarefa):
        self.conn, self.tarefa, self.seq, self.buf, self.total = conn, tarefa, 0, [], 0
        self.ultimo = time.time()

    def __call__(self, texto):
        for linha in str(texto).splitlines() or [""]:
            if self.total >= MAX_LINHAS:
                if self.total == MAX_LINHAS:
                    self.seq += 1
                    self.buf.append((self.tarefa, self.seq, "... log truncado (limite de linhas)"))
                    self.total += 1
                continue
            self.total += 1
            self.seq += 1
            self.buf.append((self.tarefa, self.seq, linha[:2000]))
        if len(self.buf) >= 50 or time.time() - self.ultimo >= 2:
            self.gravar()

    def gravar(self):
        self.ultimo = time.time()
        if not self.buf:
            return
        with self.conn.cursor() as cur:
            cur.executemany("INSERT INTO catalogo.tarefas_log (tarefa, seq, linha) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", self.buf)
        self.buf = []


def batimento(conn):
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO catalogo.executor_estado (id, visto_em, iniciado_em) VALUES (1, now(), %s)
                       ON CONFLICT (id) DO UPDATE SET visto_em = now(), iniciado_em = EXCLUDED.iniciado_em""", (INICIADO,))


def pegar_tarefa(conn):
    with conn.cursor() as cur:
        cur.execute("""UPDATE catalogo.tarefas SET status = 'rodando', iniciada_em = now()
                        WHERE id = (SELECT id FROM catalogo.tarefas WHERE status = 'pendente' ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)
                    RETURNING id, tipo, fonte, simular, etiqueta, solicitada_por""")
        r = cur.fetchone()
    return None if r is None else dict(zip(("id", "tipo", "fonte", "simular", "etiqueta", "solicitada_por"), r))


def configuracao(conn, chave, padrao):
    """Valor inteiro de catalogo.configuracao (se faltar ou estiver inválido, o padrão)."""
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT valor FROM catalogo.configuracao WHERE chave = %s", (chave,))
            r = cur.fetchone()
        return int(r[0]) if r else padrao
    except (psycopg.Error, ValueError):
        return padrao


def disparar_agenda(conn):
    """Pede à fila o que a agenda marcou para agora (ou ficou atrasado enquanto o executor/PC estava parado). Devolve quantos pedidos fez."""
    with conn.cursor() as cur:
        cur.execute("SELECT catalogo.disparar_agenda()")
        return cur.fetchone()[0]


_BACKUP_SEM_ETIQUETA = re.compile(r"^\d{8}-\d{6}$")
_BACKUP_QUALQUER = re.compile(r"^\d{8}-\d{6}(?:-.+)?$")


def _completo(d: Path):
    return d.is_dir() and (d / "MANIFESTO.txt").is_file() and (d / "dump").is_dir()


def backup_recente(pasta, horas):
    """Nome do backup completo (com ou sem etiqueta) mais novo que `horas`, ou None."""
    base = Path(pasta)
    if horas <= 0 or not base.is_dir():
        return None
    for d in sorted(base.iterdir(), reverse=True):
        if _BACKUP_QUALQUER.match(d.name) and _completo(d) and time.time() - d.stat().st_mtime < horas * 3600:
            return d.name
    return None


def apagar_backups_antigos(log, pasta, manter):
    """Guarda os `manter` backups completos mais novos SEM etiqueta e apaga os outros sem etiqueta. Etiquetados, .parcial e pastas
    desconhecidas nunca são tocados. manter = 0: não apaga nada."""
    base = Path(pasta).resolve()
    if manter <= 0 or not base.is_dir():
        return 0
    candidatos = sorted((d for d in base.iterdir() if _BACKUP_SEM_ETIQUETA.match(d.name) and _completo(d)), key=lambda d: d.name, reverse=True)
    apagados = 0
    for d in candidatos[manter:]:
        if d.resolve().parent != base:          # nunca fora da pasta de backups
            continue
        log(f"retenção dos backups: apagando {d.name} (guardo os {manter} mais novos sem etiqueta)")
        shutil.rmtree(d)
        apagados += 1
    log(f"retenção dos backups: {apagados} apagado(s), {min(len(candidatos), manter)} sem etiqueta guardado(s)")
    return apagados


def finalizar(conn, tarefa, ok, resumo, codigo=None):
    with conn.cursor() as cur:
        cur.execute("UPDATE catalogo.tarefas SET status = %s, finalizada_em = now(), codigo_saida = %s, resumo = %s WHERE id = %s",
                    ("ok" if ok else "falhou", codigo, resumo[:600], tarefa))


def pegar_trava(tarefa):
    """Trava compartilhada com pipelines/atualizar_fontes.ps1 (a de uma execução morta expira em 12 h)."""
    TRAVA.parent.mkdir(parents=True, exist_ok=True)
    if TRAVA.exists() and time.time() - TRAVA.stat().st_mtime < 12 * 3600:
        return False
    TRAVA.write_text(f"executor do painel, tarefa {tarefa}\n", encoding="utf-8")
    return True


def soltar_trava():
    try:
        TRAVA.unlink()
    except FileNotFoundError:
        pass


def sem_pilha(linha):
    """Na comparação, esconde a pilha de erros do Python (frames, 'During handling...') e deixa só as mensagens de erro, que é o que a pessoa lê."""
    return not (not linha.strip() or linha[0] in " \t" or linha.startswith(("Traceback", "The above exception", "During handling", "...")))


def rodar_comando(log, cmd, env, filtro=None):
    """Roda o comando mandando a saída para o log. Devolve o código de saída."""
    log("$ " + " ".join(cmd))
    p = subprocess.Popen(cmd, cwd=RAIZ, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1)
    fila = queue.Queue()

    def ler():
        for l in p.stdout:
            fila.put(l.rstrip("\n"))
        fila.put(None)

    threading.Thread(target=ler, daemon=True).start()
    ultimo_flush, inicio = time.time(), time.time()
    fim_da_saida = False
    while not (fim_da_saida and p.poll() is not None):
        try:
            l = fila.get(timeout=1)
            if l is None:
                fim_da_saida = True
            elif filtro is None or filtro(l):
                log(l[:400] if filtro else l)
        except queue.Empty:
            pass
        if time.time() - ultimo_flush >= 1:
            log.gravar()
            ultimo_flush = time.time()
        if time.time() - inicio > LIMITE_FONTE_SEGUNDOS:
            p.kill()
            log("tempo limite de 6 h: comando interrompido")
            break
    p.wait()
    log.gravar()
    return p.returncode


def env_pipeline():
    env = {k: v for k, v in os.environ.items() if k != "BACKUP_PASSWORD"}
    env.update(PGUSER="etl", PGPASSWORD=os.environ["ETL_PASSWORD"], PYTHONPATH=str(RAIZ / "pipelines"))
    return env


def comando_da_fonte(reg, simular, verificar=False):
    cmd = list(reg["comando"])
    script = cmd[0]
    if not (script.startswith("fontes/") and script.endswith(".py") and ".." not in script and (RAIZ / script).is_file()):
        raise ValueError(f"comando inválido no manifesto: {script}")
    return [sys.executable, "-m", "dwlib.rodar", *cmd] + (["--simular"] if simular else []) + (["--verificar"] if verificar else [])


def atualizar_uma(conn, log, fonte_id, simular):
    """Devolve (ok, texto). Registra a tentativa que não abriu carga, como atualizar_fontes.ps1 faz."""
    with conn.cursor() as cur:
        cur.execute("SELECT nome, comando FROM catalogo.fontes_registro WHERE id = %s", (fonte_id,))
        r = cur.fetchone()
        cur.execute("SELECT tabela FROM catalogo.fontes_registro_tabelas WHERE fonte = %s ORDER BY tabela", (fonte_id,))
        tabelas = [x[0] for x in cur.fetchall()]
    if r is None:
        log(f"fonte {fonte_id} não existe no registro")
        return False, f"{fonte_id}: fora do registro"
    nome, comando = r
    log(f"--- {nome}{' (simulação)' if simular else ''}")
    inicio = datetime.now().astimezone()
    try:
        cmd = comando_da_fonte({"comando": comando}, simular)
    except ValueError as e:
        log(str(e))
        return False, f"{nome}: {e}"
    codigo = rodar_comando(log, cmd, env_pipeline())
    minutos = (datetime.now().astimezone() - inicio).total_seconds() / 60
    if codigo != 0:
        log(f"FALHOU: {nome} (código {codigo}, {minutos:.1f} min)")
        return False, f"{nome}: falhou (código {codigo})"
    log(f"ok: {nome} ({minutos:.1f} min)")
    if not simular:
        with conn.cursor() as cur:
            for t in tabelas:
                try:
                    cur.execute("SELECT catalogo.registrar_tentativa(%s, %s, 'sem_mudanca', %s, %s)",
                                (t, nome, "terminou sem abrir carga: fonte sem edição nova ou nada a fazer (pedido pelo painel)", inicio))
                except psycopg.Error as e:
                    log(f"AVISO: não consegui registrar a tentativa de {t} ({e})")
    return True, f"{nome}: ok"


def derivados_de(log, fonte_id, simular):
    """Roda os resultados derivados da fonte (se houver). Devolve uma lista de (ok, texto), uma por passo."""
    saida = []
    for nome, script in DERIVADOS.get(fonte_id, []):
        log(f"--- {nome}{' (simulação)' if simular else ''}")
        if not (script.startswith("analises/") and script.endswith(".py") and ".." not in script and (RAIZ / script).is_file()):
            log(f"script inválido ou ausente: {script}")
            saida.append((False, f"{nome}: script ausente"))
            continue
        inicio = time.time()
        codigo = rodar_comando(log, [sys.executable, "-m", "dwlib.rodar", script] + (["--simular"] if simular else []), env_pipeline())
        minutos = (time.time() - inicio) / 60
        if codigo != 0:
            log(f"FALHOU: {nome} (código {codigo}, {minutos:.1f} min)")
            saida.append((False, f"{nome}: falhou (código {codigo})"))
        else:
            log(f"ok: {nome} ({minutos:.1f} min)")
            saida.append((True, f"{nome}: ok"))
    return saida


def verificar_uma(conn, log, fonte_id):
    """Compara a fonte com o banco (o --verificar do pipeline: não baixa a carga nem grava). Devolve (ok, texto)."""
    with conn.cursor() as cur:
        cur.execute("SELECT nome, comando, verificavel FROM catalogo.fontes_registro WHERE id = %s", (fonte_id,))
        r = cur.fetchone()
    if r is None or not r[2]:
        log(f"fonte {fonte_id}: sem comparação leve com a origem")
        return False, f"{fonte_id}: sem comparação leve"
    nome, comando, _ = r
    log(f"--- {nome}: fonte x banco")
    try:
        cmd = comando_da_fonte({"comando": comando}, False, verificar=True)
    except ValueError as e:
        log(str(e))
        return False, f"{nome}: {e}"
    codigo = rodar_comando(log, cmd, env_pipeline(), filtro=sem_pilha)
    if codigo != 0:
        log(f"FALHOU a comparação: {nome} (código {codigo}). A origem pode estar fora do ar; nada foi gravado.")
        return False, f"{nome}: a comparação falhou (código {codigo})"
    return True, f"{nome}: comparada"


def fechar_versao(conn, log, motivo):
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT catalogo.fechar_versao_banco(%s)", (motivo,))
            log(f"versão do banco: {cur.fetchone()[0]}")
    except psycopg.Error as e:
        log(f"AVISO: não consegui fechar a versão do banco ({e})")


def executar(conn, t):
    log = Log(conn, t["id"])
    tipo = t["tipo"]
    try:
        if tipo == "backup":
            log(f"=== backup | etiqueta: {t['etiqueta'] or '-'} | pedido por: {t['solicitada_por']} ===")
            if t["solicitada_por"].startswith("agenda"):          # só o backup agendado se pula; o do botão sempre roda
                recente = backup_recente(PASTA_BACKUPS, configuracao(conn, "backup_pular_se_recente_horas", 6))
                if recente:
                    resumo = f"pulado: já existe {recente} de menos de {configuracao(conn, 'backup_pular_se_recente_horas', 6)} h"
                    log("=== RESULTADO: " + resumo + " ===")
                    log.gravar()
                    finalizar(conn, t["id"], True, resumo, 0)
                    return
            resumo = backup.fazer_backup(log, PASTA_BACKUPS, t["etiqueta"], PG["host"], PG["port"], PG["dbname"], os.environ.get("BACKUP_PASSWORD", ""))
            try:
                n = apagar_backups_antigos(log, PASTA_BACKUPS, configuracao(conn, "backups_manter", 4))
                if n:
                    resumo += f"; {n} backup(s) antigo(s) apagado(s)"
            except OSError as e:                                  # o backup está feito: falhar na limpeza não o invalida
                log(f"AVISO: não consegui apagar os backups antigos ({e})")
            log.gravar()
            finalizar(conn, t["id"], True, resumo, 0)
            return
        if tipo in ("verificar_fonte", "verificar_fontes"):      # só leitura: não precisa da trava das atualizações
            if tipo == "verificar_fonte":
                ids = [t["fonte"]]
            else:
                with conn.cursor() as cur:
                    cur.execute("""SELECT r.id FROM catalogo.fontes_registro r JOIN catalogo.fontes_config c ON c.fonte = r.id
                                    WHERE c.ativa AND r.verificavel ORDER BY r.nome""")
                    ids = [x[0] for x in cur.fetchall()]
            log(f"=== {tipo} (só leitura: nada é baixado nem gravado) | fontes: {', '.join(ids) or 'nenhuma'} ===")
            resultados = [verificar_uma(conn, log, i) for i in ids]
            falhas = [txt for ok, txt in resultados if not ok]
            resumo = (f"{len(resultados) - len(falhas)} comparada(s), {len(falhas)} com falha: " + "; ".join(falhas)) if falhas else f"{len(resultados)} fonte(s) comparada(s); leia o log"
            log("=== RESULTADO: " + resumo + " ===")
            log.gravar()
            finalizar(conn, t["id"], not falhas, resumo, 1 if falhas else 0)
            return
        # atualizações: trava compartilhada com o agendador do Windows
        if not pegar_trava(t["id"]):
            msg = f"há outra atualização em andamento (trava {TRAVA.name}); tente de novo quando ela terminar"
            log(msg)
            log.gravar()
            finalizar(conn, t["id"], False, msg)
            return
        try:
            if tipo == "retencao":
                apagar = not t["simular"]
                log(f"=== retenção das versões fechadas | {'APAGANDO' if apagar else 'só relatório (simulação)'} | pedido por: {t['solicitada_por']} ===")
                codigo = rodar_comando(log, [sys.executable, "-m", "dwlib.rodar", "db/manutencao/limpar_versoes_fechadas.py"] + (["--apagar"] if apagar else []), env_pipeline())
                resumo = "retenção concluída" + ("" if apagar else " (simulação)") if codigo == 0 else f"a retenção falhou (código {codigo})"
                log("=== RESULTADO: " + resumo + " ===")
                log.gravar()
                finalizar(conn, t["id"], codigo == 0, resumo, codigo)
                return
            if tipo == "atualizar_fonte":
                ids = [t["fonte"]]
            else:
                with conn.cursor() as cur:
                    cur.execute("""SELECT r.id FROM catalogo.fontes_registro r JOIN catalogo.fontes_config c ON c.fonte = r.id
                                    WHERE c.ativa AND c.na_agenda AND r.modo_de_carga = 'completa' ORDER BY r.id""")
                    ids = [x[0] for x in cur.fetchall()]
            log(f"=== {tipo} | simular: {t['simular']} | fontes: {', '.join(ids) or 'nenhuma'} ===")
            resultados = []
            for i in ids:
                r = atualizar_uma(conn, log, i, t["simular"])
                resultados.append(r)
                if r[0]:                                              # a ponte só faz sentido se a fonte terminou bem
                    resultados += derivados_de(log, i, t["simular"])
            falhas = [txt for ok, txt in resultados if not ok]
            if not t["simular"] and any(ok for ok, _ in resultados):
                fechar_versao(conn, log, "atualização pelo painel em " + datetime.now().strftime("%Y-%m-%d %H:%M"))
            if falhas:
                resumo = f"{len(resultados) - len(falhas)} ok, {len(falhas)} com falha: " + "; ".join(falhas)
                log("=== RESULTADO: " + resumo + " ===")
            else:
                resumo = f"{len(resultados)} passo(s) ok" + (" (simulação)" if t["simular"] else "")
                log("=== RESULTADO: tudo ok ===")
            log.gravar()
            finalizar(conn, t["id"], not falhas, resumo, 1 if falhas else 0)
        finally:
            soltar_trava()
    except BaseException as e:      # qualquer erro do executor vira falha registrada, nunca tarefa presa em "rodando"
        try:
            log(f"ERRO do executor: {type(e).__name__}: {e}")
            log.gravar()
            finalizar(conn, t["id"], False, f"erro: {type(e).__name__}: {e}")
        except Exception:
            pass
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise


def main():
    print("executor do painel: iniciando", flush=True)
    while True:
        try:
            with conectar() as conn:
                with conn.cursor() as cur:       # tarefa que ficou "rodando" quando o executor caiu
                    cur.execute("""UPDATE catalogo.tarefas SET status = 'falhou', finalizada_em = now(), resumo = 'interrompida: o executor reiniciou'
                                    WHERE status = 'rodando'""")
                soltar_trava() if TRAVA.exists() and TRAVA.read_text(encoding="utf-8", errors="replace").startswith("executor do painel") else None
                proxima_agenda = 0.0
                while True:
                    batimento(conn)
                    if time.time() >= proxima_agenda:                 # a agenda pede o que venceu (e o que ficou atrasado enquanto o executor estava parado)
                        proxima_agenda = time.time() + 20
                        try:
                            n = disparar_agenda(conn)
                            if n:
                                print(f"agenda: {n} pedido(s) feito(s)", flush=True)
                        except psycopg.errors.InsufficientPrivilege:
                            print("agenda: db/esquema/agenda.sql ainda não foi aplicado neste banco", flush=True)
                            proxima_agenda = time.time() + 300
                        except psycopg.errors.UndefinedFunction:
                            print("agenda: db/esquema/agenda.sql ainda não foi aplicado neste banco", flush=True)
                            proxima_agenda = time.time() + 300
                    t = pegar_tarefa(conn)
                    if t:
                        print(f"tarefa {t['id']}: {t['tipo']} {t['fonte'] or ''}", flush=True)
                        executar(conn, t)
                        continue
                    time.sleep(5)
        except psycopg.Error as e:
            print(f"sem banco ({e}); nova tentativa em 15 s", flush=True)
            time.sleep(15)


if __name__ == "__main__":
    main()
