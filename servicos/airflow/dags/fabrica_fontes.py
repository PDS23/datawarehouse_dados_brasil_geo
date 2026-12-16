"""Fábrica de DAGs: um DAG `fonte_<id>` para cada fonte de fontes/<órgão>/<fonte>/fonte.yaml, mais o DAG agendado `atualizacao_agendada`.

O manifesto (fonte.yaml) é a única fonte de verdade: nome, comando, modo de carga, fases e derivados vêm dele. Entram os de modo_de_carga `completa`
(os `parametrizada` precisam de escolhas do usuário e os `bloqueada` a fonte não permite hoje).

Quais fontes viram DAG: variável DW_AIRFLOW_FONTES (ids separados por vírgula; `*` = todas, o padrão). Em servicos/airflow/.env, que fica fora do git.

DAG de uma fonte: sem agenda (disparo manual), parâmetro `simular` marcado por padrão:

    pegar_trava -> decidir -> atualizar -> [derivados...] -> fechar_versao -> soltar_trava

Fontes com `fases: [coletar, carregar]` no manifesto trocam `atualizar` por `coletar -> carregar` (o bruto fica entre as duas).

DAG agendado `atualizacao_agendada` (nasce PAUSADO): o que pipelines/atualizar_fontes.ps1 faz no Windows, para as fontes com `agendada: true`:

    pegar_trava -> [grupo da fonte 1] -> [grupo da fonte 2] -> ... -> fechar_versao -> soltar_trava

Cada grupo é o miolo do DAG da fonte (decidir -> atualizar -> derivados), na ordem do script do Windows. Uma fonte que falha NÃO derruba as seguintes.
Roda todo domingo às 00:10 e só "liga" nas semanas alinhadas à âncora (a cada 14 dias). Backup e retenção NÃO fazem parte: ficam com a agenda do painel e o Windows.
"""
import os
from datetime import datetime, timedelta

import yaml
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import Param, TaskGroup, dag

from comum import RAIZ, comando_shell, decidir, fechar_versao, pegar_trava, soltar_trava

# Fontes que pesam muito (SICAR, DETER): uma por vez (pool de tamanho 1, criado pelo airflow-init) e sem tentativas automáticas no SICAR.
PESADAS = {"sicar_imoveis", "deter_alertas"}
SEM_TENTATIVAS = {"sicar_imoveis"}
LIMITE = timedelta(hours=6)                # igual ao executor do painel
OBRIGATORIOS = ("id", "nome", "comando", "modo_de_carga")
# Ordem da atualização agendada: a de pipelines/atualizar_fontes.ps1 (a ponte PRODES x município é derivado do PRODES). Fonte agendada fora da lista vai no fim, em ordem alfabética.
ORDEM_AGENDADA = ["prodes_desmatamento", "prodes_marco_ue", "mapbiomas_alerta", "funai_terras_indigenas", "deter_alertas", "ibama_embargos",
                  "ibama_autos_infracao", "icmbio_areas_embargadas", "icmbio_autos_infracao", "sema_mt_areas_embargadas",
                  "mte_cadastro_empregadores", "sisema_mg_areas_embargadas", "idaf_es_areas_embargadas", "ibge_territorios_quilombolas",
                  "mma_unidades_conservacao", "sicar_imoveis"]
PARAM_SIMULAR = {"simular": Param(True, type="boolean", description="Marcado: só simula (não grava). Desmarque para carregar de verdade.")}
PADROES = {"retries": 2, "retry_delay": timedelta(minutes=2), "execution_timeout": LIMITE}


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


def tarefas_da_fonte(m, encadeada=False):
    """Cria as tarefas de UMA fonte (sem trava nem fechar_versao): decidir -> atualizar (ou coletar -> carregar) -> derivados.

    Devolve (primeira, ultima). `encadeada=True` é para os grupos do DAG agendado: a decisão roda mesmo se o grupo anterior falhou (all_done)
    e exige a trava desta execução, para nunca atualizar sem ela.
    """
    fonte_id = m["id"]
    comuns = dict(pool="fontes_pesadas" if fonte_id in PESADAS else "default_pool", **{**PADROES, "retries": 0 if fonte_id in SEM_TENTATIVAS else PADROES["retries"]})
    primeira = decidir.override(trigger_rule="all_done")(fonte_id, exigir_trava=True) if encadeada else decidir(fonte_id)
    if m.get("fases"):
        # coletar (baixa e guarda o bruto, sem tocar no banco) -> carregar (le o bruto e grava): se o bruto falhar nada foi gravado;
        # se o banco falhar o bruto ja existe e so a carga se repete
        coletar = BashOperator(task_id="coletar", bash_command=comando_shell(m["comando"] + ["--fase", "coletar"]), **comuns)
        ultima = BashOperator(task_id="carregar", bash_command=comando_shell(m["comando"] + ["--fase", "carregar"]), **comuns)
        primeira >> coletar >> ultima
    else:
        ultima = BashOperator(task_id="atualizar", bash_command=comando_shell(m["comando"]), **comuns)
        primeira >> ultima
    for i, d in enumerate(m.get("derivados") or [], start=1):
        derivado = BashOperator(task_id=f"derivado_{i}", bash_command=comando_shell([d["script"]]), doc_md=d.get("nome", ""))
        ultima >> derivado
        ultima = derivado
    return primeira, ultima


def criar_dag(m):
    fonte_id = m["id"]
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
        params=PARAM_SIMULAR,
        default_args={**PADROES, "retries": 0 if fonte_id in SEM_TENTATIVAS else PADROES["retries"]},
    )
    def _dag():
        trava = pegar_trava()
        primeira, ultima = tarefas_da_fonte(m)
        trava >> primeira
        fechar = fechar_versao(fonte_id)
        ultima >> fechar
        # a trava é solta no fim de qualquer jeito (all_done), mesmo se a atualização ou um derivado falhar
        [fechar, ultima] >> soltar_trava()

    return _dag()


def criar_dag_agendado(manifestos):
    ids = ", ".join(m["id"] for m in manifestos)

    @dag(
        dag_id="atualizacao_agendada",
        schedule="10 0 * * 0",             # domingos 00:10 (fuso America/Sao_Paulo); só as semanas alinhadas à âncora rodam
        start_date=datetime(2026, 1, 1),
        catchup=False,
        max_active_runs=1,
        is_paused_upon_creation=True,
        tags=["agendada"],
        doc_md=("**Atualização agendada das fontes** (o que pipelines/atualizar_fontes.ps1 faz no Windows). Nasce pausado.\n\n"
                f"Fontes, em ordem: {ids}.\n\nTodo domingo às 00:10, mas só nas semanas do ciclo (a cada 14 dias, contando da âncora). "
                "Não despause enquanto a tarefa do Windows ou a agenda do painel também atualizarem as mesmas fontes. Backup e retenção não fazem parte deste DAG."),
        params=PARAM_SIMULAR,
        default_args=PADROES,
    )
    def _dag():
        trava = pegar_trava()
        anterior = trava
        for m in manifestos:
            with TaskGroup(group_id=m["id"]):
                primeira, ultima = tarefas_da_fonte(m, encadeada=True)
            anterior >> primeira
            if anterior is not trava:
                trava >> primeira               # toda fonte depende também da trava
            anterior = ultima
        fechar = fechar_versao.override(trigger_rule="all_done")("atualizacao_agendada", exigir_trava=True)
        anterior >> fechar
        fechar >> soltar_trava()

    return _dag()


_escolhidas = _selecionadas()
_agendadas = {}
for _caminho, _m in _manifestos():
    if _m["modo_de_carga"] != "completa":
        continue
    if _escolhidas is not None and _m["id"] not in _escolhidas:
        continue
    globals()[f"fonte_{_m['id']}"] = criar_dag(_m)
    if _m.get("agendada"):
        _agendadas[_m["id"]] = _m

if _agendadas:
    _ordem = [i for i in ORDEM_AGENDADA if i in _agendadas] + sorted(i for i in _agendadas if i not in ORDEM_AGENDADA)
    globals()["atualizacao_agendada"] = criar_dag_agendado([_agendadas[i] for i in _ordem])
