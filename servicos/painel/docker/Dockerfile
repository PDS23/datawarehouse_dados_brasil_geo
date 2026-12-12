# Imagem do painel de administração do banco (servicos/painel): Python + FastAPI + driver do PostgreSQL.
# O código NÃO vai na imagem: o repositório é montado em /app (somente leitura). Reconstruir só quando requirements.txt mudar.
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

COPY requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt

# não roda como root
RUN useradd --create-home --uid 10002 painel
USER painel

WORKDIR /app
ENTRYPOINT ["python", "servicos/painel/scripts/servidor.py"]
