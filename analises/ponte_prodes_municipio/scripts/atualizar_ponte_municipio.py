"""Completa a ponte PRODES x município com os polígonos VIGENTES do PRODES que ainda não têm nenhum par.

Faz o mesmo que atualizar_ponte_municipio.ps1, mas em Python e pelo papel `etl`, para rodar dentro do contêiner do executor do painel (o .ps1 precisa
do Docker do Windows e do papel postgres). Só ACRESCENTA linhas em resultados.prodes_municipio: nenhum par existente é apagado ou alterado. A malha
municipal mudou? Use refazer_ponte_municipio.ps1 (reconstrói ao lado e troca depois de validar).

Uso (o jeito curto: infra/scripts/dw.ps1 etl analises/ponte_prodes_municipio/scripts/atualizar_ponte_municipio.py [opções]):
  --simular      só conta o que falta, por bioma; nada é gravado
  --paralelo 4   lotes simultâneos (padrão 4)
  --lote 100000  polígonos por lote (padrão 100000)

Idempotente: o índice único (id_prodes, id_municipio) e o NOT EXISTS impedem duplicata, e um lote que falhou é refeito rodando de novo.
Ao fim registra o resultado em catalogo.resultados_registrados (catalogo.registrar_ponte_prodes_municipio) com a versão do PRODES usada:
catalogo.v_resultados passa a dizer se a ponte está em dia. Pré-requisito: db/instalar.ps1 (analises/ponte_prodes_municipio/sql/02_permissoes_etl.sql).
"""
import argparse
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from dwlib import db
from dwlib.catalogo import Carga
from dwlib.sinais import tratar_sigterm

ALVO = "resultados.prodes_municipio"
FALTAM = ("FROM vetorial.prodes_desmatamento p WHERE p.vigente_ate IS NULL "
          "AND NOT EXISTS (SELECT 1 FROM resultados.prodes_municipio b WHERE b.id_prodes = p.id)")


def log(*a):
    print(time.strftime("[%H:%M:%S]"), *a, flush=True)


def um(conn, sql, params=None):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


def lote(b, tentativas=2):
    """Calcula um lote (bioma, faixa de ids) numa conexão própria. Devolve (ok, bioma, min, max, n, segundos, inseridas, mensagem)."""
    bioma, minimo, maximo, n = b
    ultimo = ""
    for t in range(1, tentativas + 1):
        t0 = time.time()
        try:
            with db.conectar() as conn:
                with conn.cursor() as cur:
                    cur.execute("SET statement_timeout = 0")
                    cur.execute("""INSERT INTO resultados.prodes_municipio (id_prodes, id_municipio)
                                   SELECT p.id, m.id_municipio FROM vetorial.prodes_desmatamento p
                                     JOIN dim.municipios m ON ST_Intersects(p.geom, m.geom)
                                    WHERE p.vigente_ate IS NULL AND p.bioma = %s AND p.id BETWEEN %s AND %s
                                      AND NOT EXISTS (SELECT 1 FROM resultados.prodes_municipio x WHERE x.id_prodes = p.id)
                                   ON CONFLICT DO NOTHING""", (bioma, minimo, maximo))
                    inseridas = cur.rowcount
                conn.commit()
            return True, bioma, minimo, maximo, n, int(time.time() - t0), inseridas, ""
        except Exception as e:                                   # um lote que falha não derruba os outros: o resumo diz quais
            ultimo = f"{type(e).__name__}: {e}"
            if t < tentativas:
                time.sleep(20)
    return False, bioma, minimo, maximo, n, 0, 0, ultimo


def main():
    tratar_sigterm()
    ap = argparse.ArgumentParser(description="Completa a ponte PRODES x município (só acrescenta)")
    ap.add_argument("--simular", action="store_true", help="só conta o que falta; não grava nada")
    ap.add_argument("--paralelo", type=int, default=4)
    ap.add_argument("--lote", type=int, default=100000)
    args = ap.parse_args()

    conn = db.conectar()
    if not (um(conn, "SELECT to_regclass('resultados.prodes_municipio') IS NOT NULL AND to_regclass('vetorial.prodes_desmatamento') IS NOT NULL")[0]):
        raise SystemExit("falta resultados.prodes_municipio ou vetorial.prodes_desmatamento: instale o banco (db/instalar.ps1) e carregue o PRODES antes.")
    if um(conn, "SELECT count(*) FROM dim.municipios WHERE geom IS NOT NULL")[0] == 0:
        raise SystemExit("dim.municipios está sem geometria: carregue a malha municipal (fontes/ibge/municipios) antes.")

    pares, vigentes, sem_par = um(conn, f"SELECT (SELECT count(*) FROM resultados.prodes_municipio), "
                                        f"(SELECT count(*) FROM vetorial.prodes_desmatamento WHERE vigente_ate IS NULL), (SELECT count(*) {FALTAM})")
    log(f"ponte: {pares} pares | polígonos vigentes do PRODES: {vigentes} | sem nenhum par: {sem_par}")
    ja_registrada = um(conn, "SELECT count(*) FROM catalogo.resultados_registrados WHERE tabela = %s", (ALVO,))[0] > 0
    if sem_par == 0:
        log("nada a calcular: todo polígono vigente já tem par.")
        if args.simular or ja_registrada:
            return
        log("a ponte ainda não está registrada em catalogo.resultados_registrados: registrando.")
    else:
        with conn.cursor() as cur:
            cur.execute(f"SELECT bioma, count(*) {FALTAM} GROUP BY bioma ORDER BY 2 DESC")
            for bioma, n in cur.fetchall():
                log(f"  {bioma}: {n} polígonos")
        if args.simular:
            log("SIMULAÇÃO: nada foi gravado.")
            return

    with Carga(conn, "ponte_prodes_municipio", dataset=ALVO, parametros=vars(args), simular=args.simular) as carga:
        if sem_par:
            with conn.cursor() as cur:
                cur.execute(f"""SELECT bioma, min(id), max(id), count(*) FROM (
                                    SELECT bioma, id, (row_number() OVER (PARTITION BY bioma ORDER BY id) - 1) / %s AS lote {FALTAM}
                                ) t GROUP BY bioma, lote ORDER BY count(*) DESC, bioma, lote""", (args.lote,))
                lotes = cur.fetchall()
            conn.commit()
            log(f"{len(lotes)} lotes de até {args.lote} polígonos, {args.paralelo} em paralelo")
            t0, feitos, falhas = time.time(), 0, []
            with ThreadPoolExecutor(max_workers=max(1, args.paralelo)) as pool:
                for f in as_completed([pool.submit(lote, b) for b in lotes]):
                    ok, bioma, minimo, maximo, n, seg, inseridas, msg = f.result()
                    feitos += 1
                    if ok:
                        carga.inseridas += inseridas
                        log(f"lote {feitos}/{len(lotes)} ok: {bioma} {minimo}-{maximo} ({n} polígonos, {inseridas} pares, {seg} s)")
                    else:
                        falhas.append((bioma, minimo, maximo))
                        log(f"lote FALHOU: {bioma} {minimo}-{maximo}: {msg}")
            carga.lidas = sem_par
            log(f"carga terminou em {(time.time() - t0) / 60:.1f} min; lotes com falha: {len(falhas)}")
            pares, restam = um(conn, f"SELECT (SELECT count(*) FROM resultados.prodes_municipio), (SELECT count(*) {FALTAM})")
            log(f"depois: {pares} pares | polígonos vigentes ainda sem par: {restam} (esperado: só os que ficam fora de qualquer município)")
            if falhas:
                raise RuntimeError(f"{len(falhas)} lote(s) falharam: rode de novo (só o que falta é refeito). O resultado NÃO foi registrado.")
        conn.commit()
        if um(conn, "SELECT count(*) FROM catalogo.versoes_fonte WHERE dataset = 'vetorial.prodes_desmatamento'")[0] == 0:
            carga.avisos.append("o PRODES ainda não tem versão em catalogo.versoes_fonte: o resultado não foi registrado")
            log("AVISO: " + carga.avisos[-1])
            return
        novo = um(conn, "SELECT catalogo.registrar_ponte_prodes_municipio()")[0]
        conn.commit()
        log(f"resultado registrado em catalogo.resultados_registrados (id {novo})")
        with conn.cursor() as cur:
            cur.execute("SELECT tabela || ' | ' || situacao FROM catalogo.v_resultados WHERE tabela = %s", (ALVO,))
            for (linha,) in cur.fetchall():
                log("  v_resultados: " + linha)


if __name__ == "__main__":
    main()
