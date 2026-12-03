# Imagem da coleta automatizada (ETL): Python + bibliotecas de banco, HTTP e leitura de shapefile.
# O codigo NAO vai na imagem: o repositorio e montado em /app (infra/docker-compose.etl.yml),
# entao editar um pipeline nao exige reconstruir nada. Reconstruir so quando requirements.txt mudar.
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/scripts_comuns \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

COPY requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt

WORKDIR /app
# Lancador comum (scripts_comuns/dwlib/rodar.py): roda o script como `python script.py` e, se ele falhar antes de abrir a carga,
# registra a falha em catalogo.tentativas_fonte. Argumento que nao e um .py (ex.: -c "...") cai no python puro.
ENTRYPOINT ["python", "-m", "dwlib.rodar"]
