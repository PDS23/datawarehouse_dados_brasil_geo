# Orquestração com Apache Airflow (módulo opcional)

O [Apache Airflow](https://airflow.apache.org/) agenda, encadeia e acompanha tarefas. Aqui ele roda os pipelines do repositório como **DAGs** (fluxos escritos em Python): cada fonte vira
um fluxo com tentativas, dependências, histórico de execuções e uma interface para acompanhar e refazer. É **opcional**: o painel de administração, o executor e a agenda interna
(`servicos/painel/`) e as tarefas agendadas do Windows seguem funcionando sozinhos, e quem não quer o Airflow não precisa subir nada.

O Airflow **orquestra, não é fonte da verdade**: o que foi carregado, de qual versão da fonte e quando continua registrado em `catalogo.cargas` e `catalogo.versoes_fonte`, escrito pelos
próprios pipelines. O Airflow guarda só o histórico das execuções, num PostgreSQL **só dele**; o `data_warehouse` não recebe nenhum objeto do Airflow.

## Subir

```powershell
.\infra\scripts\airflow.ps1 up        # na primeira vez cria servicos\airflow\.env (segredos aleatórios, fora do git) e constrói a imagem
.\infra\scripts\airflow.ps1 status
.\infra\scripts\airflow.ps1 logs
.\infra\scripts\airflow.ps1 down      # para e remove os contêineres; o histórico (volumes) fica
```

Interface em `http://127.0.0.1:8089` (a porta vem de `AIRFLOW_PORT`). Usuário e senha do administrador estão em `servicos/airflow/.env`. A interface escuta **só** em `127.0.0.1`; abrir para
outras máquinas (Tailscale, proxy) é decisão de quem instala e não vem pronto. Requisitos: o papel `etl` criado (`infra/scripts/criar_papel_etl.ps1`) e a stack principal de pé.

## O que sobe

| Contêiner | Para quê |
|---|---|
| `dw-airflow-apiserver` | a interface web e a API |
| `dw-airflow-scheduler` | decide o que roda e roda as tarefas (executor local, sem Redis nem workers) |
| `dw-airflow-dag-processor` | lê os arquivos de `dags/` e os transforma em DAGs |
| `dw-airflow-db` | PostgreSQL de metadados do Airflow (não é o `data_warehouse`) |
| `dw-airflow-init` | roda uma vez: migra o banco do Airflow e cria o administrador |

## Como as tarefas chamam os pipelines

A imagem traz um ambiente Python separado (`/opt/airflow/dw-venv`) com as bibliotecas de `pipelines/docker/requirements.txt` (a mesma lista do contêiner `etl` e do executor do painel). Ele é
separado de propósito: o Airflow fixa versões de muitas bibliotecas e os pipelines não podem brigar com elas. O repositório é montado em `/app`, e uma tarefa roda o pipeline pelo lançador
comum do projeto, que registra a falha em `catalogo.tentativas_fonte` se o script morrer antes de abrir a carga:

```python
BashOperator(task_id="atualizar", bash_command="cd /app && PYTHONPATH=/app/pipelines /opt/airflow/dw-venv/bin/python -m dwlib.rodar fontes/<órgão>/<fonte>/scripts/<script>.py --simular")
```

O agendador roda como `root` (só ele; a interface e o processador de DAGs rodam sem privilégio), como os contêineres `etl` e `executor`: é ele que executa as tarefas, e os pipelines gravam o arquivo bruto em pastas do repositório que pertencem a `root`. Com o usuário padrão do Airflow a gravação falha com `Permission denied` **depois** de o pipeline já ter gravado no banco (a carga fica `falhou` apesar de os dados estarem lá).

Os pipelines entram no `data_warehouse` com o papel `etl` (senha vinda de `infra/.env`, como no contêiner `etl`). Código de pipeline novo vale na hora (o repositório é montado); só uma mudança em
`requirements.txt` ou na versão do Airflow pede `up` de novo para reconstruir a imagem.

## Os DAGs das fontes (gerados)

`dags/fabrica_fontes.py` lê o manifesto de cada fonte (`fontes/<órgão>/<fonte>/fonte.yaml`) e gera um DAG `fonte_<id>` para cada uma de carga `completa` (as `parametrizada` e `bloqueada` ficam de fora).
O manifesto é a única fonte da verdade: nome, comando e `derivados` vêm dele, então fonte nova ou comando alterado aparece sozinho (o Airflow relê a pasta a cada poucos minutos).

```
pegar_trava -> decidir -> atualizar -> derivado_1... -> fechar_versao -> soltar_trava
```

| Tarefa | O que faz |
|---|---|
| `pegar_trava` / `soltar_trava` | a mesma trava (`infra/logs/atualizar_fontes.lock`, expira em 12 h) que a atualização agendada do Windows e o executor do painel usam: duas atualizações nunca rodam juntas. Quem não consegue a trava tenta de novo a cada 10 min por ~2 h. A trava só é solta por quem a pegou, e sempre ao fim (mesmo com falha) |
| `decidir` | consulta `catalogo.fontes_config`. Só a execução **agendada** exige fonte ativa e na agenda; o disparo manual roda sempre, como o botão do painel |
| `atualizar` | roda o pipeline pelo lançador comum (`dwlib.rodar`) com o comando do manifesto. 2 tentativas com 2 min de espera (SICAR, nenhuma); limite de 6 h |
| `derivado_N` | resultados de `analises/` declarados em `derivados` (ex.: a ponte PRODES x município depois do PRODES), com o mesmo `simular` |
| `fechar_versao` | fecha uma versão do banco (`catalogo.fechar_versao_banco`) depois de uma atualização de verdade; em simulação não faz nada |

**Fontes com duas fases.** Quando o manifesto declara `fases: [coletar, carregar]` (hoje FUNAI, quilombolas do IBGE, IDAF-ES e Sisema-MG), o DAG troca `atualizar` por duas tarefas com o arquivo bruto no meio:

| Tarefa | O que faz |
|---|---|
| `coletar` | baixa a fonte (com a leitura prévia, quando a fonte tem) e guarda o bruto em `bruto/`. **Não toca no banco**: se falhar, nada foi gravado |
| `carregar` | lê o bruto e grava no banco. Só carrega se o bruto for **mais novo que a última carga `ok`** do pipeline; senão responde "nada a carregar" (por exemplo, quando a fonte não mudou e o `coletar` não baixou nada). Se falhar, o bruto já existe e basta refazer esta tarefa |

O mesmo vale na linha de comando: `--fase coletar` e `--fase carregar` no script da fonte (sem `--fase`, faz as duas, como o Windows e o executor do painel continuam chamando). Com `simular`, o `coletar` ainda guarda o bruto (é só um arquivo) e o `carregar` reconcilia e desfaz: nada vai para o banco.

Todo DAG nasce **pausado e sem agenda** (disparo manual) e tem o parâmetro `simular`, **marcado por padrão**: só desmarque para carregar de verdade. SICAR e DETER usam o pool `fontes_pesadas` (tamanho 1,
criado pelo `airflow-init`): uma fonte pesada por vez.

## A atualização agendada (`atualizacao_agendada`)

Um DAG à parte faz no Airflow o que `pipelines/atualizar_fontes.ps1` faz no Windows: atualiza, uma depois da outra, as fontes marcadas `agendada: true` no manifesto.

```
pegar_trava -> [grupo da fonte 1] -> [grupo da fonte 2] -> ... -> fechar_versao -> soltar_trava
```

- **Cada grupo** é o miolo do DAG da fonte (`decidir`, `atualizar` ou `coletar` e `carregar`, e os derivados), na ordem do script do Windows; as fontes agendadas fora dessa ordem vão no fim.
- **Uma fonte que falha não derruba as seguintes**: cada `decidir` roda mesmo se o grupo anterior falhou, mas só com a trava desta execução. A trava é pega uma vez no início e solta no fim, e a versão do banco fecha uma vez no fim.
- **Quando roda:** todo domingo às 00:10 (fuso de São Paulo), e só "liga" nas semanas do ciclo: a cada 14 dias, contando da âncora `DW_AIRFLOW_ANCORA` (padrão `2026-10-25`; intervalo em `DW_AIRFLOW_INTERVALO_DIAS`). Nas outras semanas todos os grupos são pulados. Uma execução disparada à mão ignora o ciclo e a agenda do painel.
- **Nasce pausado.** Backup e retenção não fazem parte dele: continuam com a agenda do painel e com o agendador do sistema, porque o Airflow só tem o papel `etl` e não deve receber a credencial de backup.
- **Só as fontes escolhidas em `DW_AIRFLOW_FONTES` entram**, como nos outros DAGs.

**Não despause enquanto outra coisa também atualizar as mesmas fontes** (tarefa do Windows ou agenda do painel): a trava impede que rodem ao mesmo tempo, mas cada uma faria sua própria atualização. Para o Airflow assumir o agendamento, desligue antes a outra.

**Quais fontes viram DAG:** a variável `DW_AIRFLOW_FONTES` (ids separados por vírgula; `*` = todas, o padrão) em `servicos/airflow/.env`. Para limitar este computador a uma fonte:
`DW_AIRFLOW_FONTES=funai_terras_indigenas` e `.\infra\scripts\airflow.ps1 up` (as demais nem são geradas, e a interface fica limpa).

`exemplos/fonte_funai_manual.py` é o mesmo DAG da FUNAI escrito à mão, para aprender o formato (fica fora de `dags/`, então não é carregado).

## Escrever um DAG

Um arquivo `.py` em `servicos/airflow/dags/` é um DAG; o Airflow o encontra sozinho em poucos segundos. `dags/exemplo_minimo.py` mostra o formato e confere a instalação de ponta a ponta
(função Python, comando no ambiente dos pipelines e conexão com o banco). Convenções:

- DAG de fonte não se escreve: vem do manifesto (acima). Um DAG avulso vai em `dags/` com o `dag_id` igual ao nome do arquivo;
- **sem agenda** (`schedule=None`) enquanto o agendamento for do Windows ou da agenda interna do painel: disparo manual na interface;
- todo DAG novo **nasce pausado** (`AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION`); um DAG pausado aceita o disparo mas deixa a execução "na fila" até ser despausado;
- coleta só do que se pediu: rode primeiro em `--simular`.

## Convivência com o resto

- **Não despause um DAG agendado enquanto o Windows ou o executor do painel também agendam a mesma fonte**: a coleta rodaria em duplicidade. A trava `infra/logs/atualizar_fontes.lock`
  protege as atualizações do Windows e do executor entre si; os DAGs devem respeitá-la.
- A senha do papel `etl` fica no ambiente dos contêineres do Airflow, visível ao código dos DAGs. É um módulo de operação, não de multiusuário: quem escreve DAGs tem o poder do `etl`.

## Recomeçar do zero

```powershell
.\infra\scripts\airflow.ps1 down
docker volume rm data-warehouse_airflow-db-dados data-warehouse_airflow-logs
Remove-Item servicos\airflow\.env     # na próxima subida os segredos são gerados de novo
```

## Arquivos

| Arquivo | O que é |
|---|---|
| `docker/Dockerfile` | imagem oficial do Airflow + o ambiente Python dos pipelines |
| `dags/` | `fabrica_fontes.py` (gera um DAG por fonte), `comum.py` (trava, decidir, versão) e DAGs avulsos |
| `exemplos/` | DAG da FUNAI escrito à mão, para estudo (não é carregado) |
| `.env.example` | modelo dos segredos (o `.env` real é criado por `airflow.ps1` e não vai para o git) |
| `../../infra/docker-compose.airflow.yml` | a stack (perfil `airflow`) |
| `../../infra/scripts/airflow.ps1` | atalho: `up`, `down`, `restart`, `logs`, `status` |
