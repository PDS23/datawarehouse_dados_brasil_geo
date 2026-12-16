"""Peças comuns dos DAGs de fonte (usadas por fabrica_fontes.py). Este arquivo não define DAG.

Repete, para o Airflow, as regras que o executor do painel (servicos/painel/scripts/executor.py) já segue:
  - trava compartilhada com o agendador do Windows e com o executor (infra/logs/atualizar_fontes.lock; a de uma execução morta expira em 12 h);
  - decidir: só a execução AGENDADA exige fonte ativa e na agenda; o disparo manual roda sempre (como o botão "atualizar" do painel);
  - depois de uma atualização de verdade (sem simular) que terminou bem, fecha uma versão do banco (catalogo.fechar_versao_banco).
Os pipelines entram no data_warehouse com o papel etl (variáveis PG* do contêiner), como nos contêineres etl e executor.
"""
import os
import shlex
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
from airflow.sdk import get_current_context, task
from airflow.sdk.exceptions import AirflowSkipException

RAIZ = Path(os.environ.get("DW_RAIZ", "/app"))
TRAVA = RAIZ / "infra" / "logs" / "atualizar_fontes.lock"
TRAVA_VALIDADE_S = 12 * 3600
PIPELINES = "cd /app && PYTHONPATH=/app/pipelines /opt/airflow/dw-venv/bin/python -m dwlib.rodar"
# Marcador do dono da trava: "airflow, DAG x, execução y". Só soltamos a trava que é nossa.
# Ciclo da atualização agendada: o DAG roda todo domingo e só "liga" nas semanas alinhadas à âncora (como as do Windows: domingos alternados).
ANCORA = date.fromisoformat(os.environ.get("DW_AIRFLOW_ANCORA", "2026-10-25"))
INTERVALO_DIAS = int(os.environ.get("DW_AIRFLOW_INTERVALO_DIAS", "14"))
FUSO = ZoneInfo("America/Sao_Paulo")
SIMULAR_JINJA = "{% if params.simular %} --simular{% endif %}"


def semana_ligada(dia):
    """True se `dia` cai num ciclo de atualização (a cada INTERVALO_DIAS dias, contando da âncora)."""
    return (dia - ANCORA).days % INTERVALO_DIAS == 0


def comando_shell(argumentos):
    """Monta o comando de um pipeline (lista do fonte.yaml) para o shell, com as aspas certas, e o --simular conforme o parâmetro do disparo."""
    return f"{PIPELINES} {shlex.join(argumentos)}{SIMULAR_JINJA}"


def _dono():
    ctx = get_current_context()
    return f"airflow, DAG {ctx['dag'].dag_id}, execucao {ctx['run_id']}"


def _conectar():
    # as variáveis PGHOST, PGPORT, PGDATABASE, PGUSER e PGPASSWORD do contêiner bastam (libpq)
    return psycopg.connect(connect_timeout=15, autocommit=True)


@task(retries=12, retry_delay=600)          # espera até ~2 h por outra atualização terminar
def pegar_trava():
    TRAVA.parent.mkdir(parents=True, exist_ok=True)
    if TRAVA.exists():
        idade = time.time() - TRAVA.stat().st_mtime
        if idade < TRAVA_VALIDADE_S:
            dono = TRAVA.read_text(encoding="utf-8", errors="replace").strip()
            raise RuntimeError(f"outra atualização em andamento ({dono}; trava de {idade / 60:.0f} min); o Airflow tenta de novo em 10 min")
        print(f"trava antiga ({idade / 3600:.1f} h, de uma execução que morreu): tomando conta dela")
    TRAVA.write_text(_dono() + "\n", encoding="utf-8")
    print(f"trava pega: {_dono()}")


@task(trigger_rule="all_done")               # roda mesmo se algo antes falhou
def soltar_trava():
    if not TRAVA.exists():
        print("sem trava para soltar")
        return
    dono = TRAVA.read_text(encoding="utf-8", errors="replace").strip()
    if dono == _dono():
        TRAVA.unlink()
        print("trava solta")
    else:
        print(f"a trava é de outro ({dono}); não mexi")


def _trava_e_nossa():
    return TRAVA.exists() and TRAVA.read_text(encoding="utf-8", errors="replace").strip() == _dono()


@task
def decidir(fonte_id, exigir_trava=False):
    ctx = get_current_context()
    if exigir_trava and not _trava_e_nossa():
        # os grupos do DAG agendado rodam mesmo se o anterior falhou (all_done), mas NUNCA sem a trava desta execução
        raise RuntimeError("esta execução não tem a trava (outra atualização em andamento ou pegar_trava falhou): a fonte não roda")
    tipo = getattr(ctx["dag_run"].run_type, "value", ctx["dag_run"].run_type)
    with _conectar() as conn:
        linha = conn.execute("SELECT ativa, na_agenda FROM catalogo.fontes_config WHERE fonte = %s", (fonte_id,)).fetchone()
    ativa, na_agenda = linha if linha else (False, False)
    print(f"fonte {fonte_id}: ativa={ativa}, na_agenda={na_agenda}; execução {tipo}; simular={ctx['params'].get('simular')}")
    if tipo == "scheduled":
        dia = ctx["dag_run"].run_after.astimezone(FUSO).date()
        if not semana_ligada(dia):
            raise AirflowSkipException(f"{dia}: semana fora do ciclo de {INTERVALO_DIAS} dias (âncora {ANCORA}): nada a fazer")
        if not (ativa and na_agenda):
            raise AirflowSkipException("execução agendada de uma fonte que não está ativa e na agenda (painel, tela Agenda): pulada")
    if tipo != "scheduled":
        print("disparo manual: roda mesmo que a fonte esteja fora da agenda (como o botão do painel)")


@task
def fechar_versao(fonte_id, exigir_trava=False):
    ctx = get_current_context()
    if ctx["params"].get("simular"):
        print("simulação: não fecha versão do banco")
        return
    if exigir_trava and not _trava_e_nossa():
        raise AirflowSkipException("sem a trava desta execução: não fecha versão")
    motivo = f"atualização pelo Airflow ({fonte_id}) em {datetime.now().strftime('%Y-%m-%d %H:%M')}"
    with _conectar() as conn:
        versao = conn.execute("SELECT catalogo.fechar_versao_banco(%s)", (motivo,)).fetchone()[0]
    print(f"versão do banco: {versao}")
