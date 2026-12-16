# Imagem do Airflow (servicos/airflow): a imagem oficial + um ambiente Python separado (venv) com as bibliotecas dos pipelines.
# O venv fica separado do Python do próprio Airflow de propósito: o Airflow fixa versões de muitas bibliotecas, e os pipelines (pipelines/docker/requirements.txt,
# a mesma lista do contêiner etl e do executor do painel) não podem brigar com elas. As tarefas chamam /opt/airflow/dw-venv/bin/python.
# O código NÃO vai na imagem: o repositório é montado em /app. Reconstruir só quando a versão do Airflow ou os requirements mudarem.
FROM apache/airflow:3.4.1

COPY --from=pipelines requirements.txt /tmp/requirements.txt
RUN python -m venv /opt/airflow/dw-venv \
 && /opt/airflow/dw-venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt
