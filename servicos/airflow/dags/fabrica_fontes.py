"""Fábrica de DAGs: um DAG `fonte_<id>` para cada fonte de fontes/<órgão>/<fonte>/fonte.yaml.

O manifesto (fonte.yaml) é a única fonte de verdade: nome, comando, modo de carga e derivados vêm dele. Entram os de modo_de_carga `completa`
(os `parametrizada` precisam de escolhas do usuário e os `bloqueada` a fonte não permite hoje).

Quais fontes viram DAG: variável DW_AIRFLOW_FONTES (ids separados por vírgula; `*` = todas, o padrão). Em servicos/airflow/.env, que fica fora do git.

Cada DAG, sem agenda (disparo manual) e com o parâmetro `simular` marcado por padrão:

    pegar_trava -> decidir -> atualizar -> [derivados...] -> fechar_versao -> soltar_trava

Fontes com `fases: [coletar, carregar]` no manifesto trocam `atualizar` por `coletar -> carregar` (o bruto fica entre as duas).
"""
import os
from datetime import datetime, timedelta
from pathlib import Path

import yaml
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import Param, dag

from comum import RAIZ, comando_shell, decidir, fechar_versao, pegar_trava, soltar_trava

# Fontes que pesam muito (SICAR, DETER): uma por vez (pool de tamanho 1, criado pelo airflow-init) e sem tentativas automáticas no SICAR.
PESADAS = {"sicar_imoveis", "deter_alertas"}
SEM_TENTATIVAS = {"sicar_imoveis"}
LIMITE = timedelta(hours=6)                # igual ao executor do painel
OBRIGATORIOS = ("id", "nome", "comando", "modo_de_carga")


def _selecionadas():
    valor = os.environ.get("DW_AIRFLOW_FONTES", "*").strip()
    return None if valor in ("", "*") else {v.strip() for v in valor.split(",") if v.strip()}


def _manifestos():
    for caminho in sorted((RAIZ / "fontes").glob("*/*/fonte.yaml")):
        try:
            m = yaml.safe_load(caminho.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as e:
            print(f"AVISO fabrica_fontes: {caminho} ilegível ({e}); ignorado")
            continue
        if not isinstance(m, dict) or any(not m.get(c) for c in OBRIGATORIOS):
            print(f"AVISO fabrica_fontes: {caminho} sem campos obrigatórios; ignorado")
            continue
        yield caminho, m


def criar_dag(m):
    fonte_id = m["id"]
    pesada = fonte_id in PESADAS
    doc = (f"**{m['nome']}**\n\n{m.get('descricao', '')}\n\nTabelas: {', '.join(m.get('tabelas', []))}\n\n"
           f"Comando: `{' '.join(m['comando'])}`\n\nSem agenda: disparo manual. `simular` marcado só simula (não grava).")

    @dag(
        dag_id=f"fonte_{fonte_id}",
        schedule=None,
        start_date=datetime(2026, 1, 1),
        catchup=False,
        max_active_runs=1,
        tags=["fonte", m.get("grupo", "sem grupo")] + (["agendada"] if m.get("agendada") else []),
        doc_md=doc,
        params={"simular": Param(True, type="boolean", description="Marcado: só simula (não grava). Desmarque para carregar de verdade.")},
        default_args={"retries": 0 if fonte_id in SEM_TENTATIVAS else 2, "retry_delay": timedelta(minutes=2), "execution_timeout": LIMITE},
    )
    def _dag():
        trava = pegar_trava()
        passo = decidir(fonte_id)
        pool = "fontes_pesadas" if pesada else "default_pool"
        if m.get("fases"):
            # coletar (baixa e guarda o bruto, sem tocar no banco) -> carregar (le o bruto e grava): se o bruto falhar nada foi gravado;
            # se o banco falhar o bruto ja existe e so a carga se repete
            coletar = BashOperator(task_id="coletar", bash_command=comando_shell(m["comando"] + ["--fase", "coletar"]), pool=pool)
            atualizar = BashOperator(task_id="carregar", bash_command=comando_shell(m["comando"] + ["--fase", "carregar"]), pool=pool)
            trava >> passo >> coletar >> atualizar
        else:
            atualizar = BashOperator(task_id="atualizar", bash_command=comando_shell(m["comando"]), pool=pool)
            trava >> passo >> atualizar
        ultimo = atualizar
        for i, d in enumerate(m.get("derivados") or [], start=1):
            derivado = BashOperator(task_id=f"derivado_{i}", bash_command=comando_shell([d["script"]]), doc_md=d.get("nome", ""))
            ultimo >> derivado
            ultimo = derivado
        fechar = fechar_versao(fonte_id)
        ultimo >> fechar
        # a trava é solta no fim de qualquer jeito (all_done), mesmo se a atualização ou um derivado falhar
        [fechar, atualizar] >> soltar_trava()

    return _dag()


_escolhidas = _selecionadas()
for _caminho, _m in _manifestos():
    if _m["modo_de_carga"] != "completa":
        continue
    if _escolhidas is not None and _m["id"] not in _escolhidas:
        continue
    globals()[f"fonte_{_m['id']}"] = criar_dag(_m)
