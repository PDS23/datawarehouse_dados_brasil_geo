"""DAG mínimo para conferir que a instalação do Airflow funciona de ponta a ponta (não coleta nada, não grava nada).

Três tarefas em sequência:
  1. `ola`            função Python rodando dentro do Airflow;
  2. `ambiente`       comando de shell no ambiente Python dos pipelines (/opt/airflow/dw-venv): confere que as bibliotecas estão lá;
  3. `banco`          entra no data_warehouse com o papel etl (dwlib.db.conectar) e só pergunta quem é: confere a conexão.
Disparo manual (sem agenda): na interface, abra o DAG e use "Trigger".
"""
from datetime import datetime

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import dag, task

PIPELINES = "cd /app && PYTHONPATH=/app/pipelines /opt/airflow/dw-venv/bin/python"


@dag(schedule=None, start_date=datetime(2026, 1, 1), catchup=False, tags=["exemplo"])
def exemplo_minimo():
    @task
    def ola():
        print("Airflow funcionando: esta linha aparece no log da tarefa.")

    ambiente = BashOperator(
        task_id="ambiente",
        bash_command=f"{PIPELINES} -c \"import psycopg, requests, yaml, pyogrio; print('bibliotecas dos pipelines ok')\"",
    )
    banco = BashOperator(
        task_id="banco",
        bash_command=f"{PIPELINES} -c \"from dwlib.db import conectar; c = conectar(); print('entrei como', c.execute('SELECT current_user').fetchone()[0])\"",
    )
    ola() >> ambiente >> banco


exemplo_minimo()
