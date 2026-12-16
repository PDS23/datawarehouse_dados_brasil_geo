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

## Escrever um DAG

Um arquivo `.py` em `servicos/airflow/dags/` é um DAG; o Airflow o encontra sozinho em poucos segundos. `dags/exemplo_minimo.py` mostra o formato e confere a instalação de ponta a ponta
(função Python, comando no ambiente dos pipelines e conexão com o banco). Convenções:

- um DAG por fonte, `fonte_<id da fonte>.py`, com o `dag_id` igual ao nome do arquivo;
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
| `dags/` | os DAGs |
| `.env.example` | modelo dos segredos (o `.env` real é criado por `airflow.ps1` e não vai para o git) |
| `../../infra/docker-compose.airflow.yml` | a stack (perfil `airflow`) |
| `../../infra/scripts/airflow.ps1` | atalho: `up`, `down`, `restart`, `logs`, `status` |
