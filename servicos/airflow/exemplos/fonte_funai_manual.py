"""EXEMPLO DIDÁTICO (fora da pasta dags/, não é carregado): o mesmo DAG que a fábrica (dags/fabrica_fontes.py) gera hoje para a FUNAI, escrito à mão
para aprender o formato. DAG da fonte FUNAI (terras indígenas): atualiza vetorial.funai_terras_indigenas e confere o que foi registrado.

Sem agenda (disparo manual na interface). Duas tarefas em sequência:
  1. `atualizar`  roda o pipeline da fonte pelo lançador comum (dwlib.rodar), no ambiente Python dos pipelines.
                  O parâmetro `simular` (marcado por padrão) acrescenta --simular: lê a fonte e compara, mas não grava nada.
  2. `conferir`   lê em catalogo.cargas a última carga deste pipeline e mostra no log (o registro é feito pelo próprio pipeline, não pelo Airflow).
Tentativas: se `atualizar` falhar (a fonte às vezes cai ou dá erro de SSL), o Airflow tenta mais 2 vezes, com 2 minutos de espera.
"""
import shlex
from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import Param, dag

PIPELINES = "cd /app && PYTHONPATH=/app/pipelines /opt/airflow/dw-venv/bin/python"
SCRIPT = "fontes/funai/terras_indigenas/scripts/terras_indigenas.py"

CONFERIR = (
    "from dwlib.db import conectar; "
    "c = conectar(); "
    "l = c.execute(\"SELECT id, status, iniciada_em::timestamp(0), linhas_lidas, linhas_inseridas, linhas_atualizadas "
    "FROM catalogo.cargas WHERE pipeline = 'funai_terras_indigenas' ORDER BY id DESC LIMIT 1\").fetchone(); "
    "print('ultima carga registrada (id, status, inicio, lidas, inseridas, atualizadas):', l)"
)


@dag(
    dag_id="fonte_funai_terras_indigenas",
    schedule=None,                       # sem agenda: só roda quando alguém dispara
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["fonte", "funai"],
    params={"simular": Param(True, type="boolean", description="Marcado: só simula (não grava). Desmarque para carregar de verdade.")},
    default_args={"retries": 2, "retry_delay": timedelta(minutes=2)},
)
def fonte_funai_terras_indigenas():
    atualizar = BashOperator(
        task_id="atualizar",
        # {{ params.simular }} é preenchido na hora do disparo (Jinja): True acrescenta --simular.
        bash_command=f"{PIPELINES} -m dwlib.rodar {SCRIPT}" + "{% if params.simular %} --simular{% endif %}",
    )
    conferir = BashOperator(
        task_id="conferir",
        bash_command=f"{PIPELINES} -c {shlex.quote(CONFERIR)}",   # shlex.quote protege as aspas do código Python dentro do comando de shell
        retries=0,                       # conferir não precisa tentar de novo
    )
    atualizar >> conferir


fonte_funai_terras_indigenas()
