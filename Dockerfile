# Imagem da API. Multi-stage: a etapa "build" instala dependências; a final só copia o resultado.
FROM python:3.13-slim AS build
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.13-slim
WORKDIR /app
COPY --from=build /install /usr/local
# Usuário sem privilégios: se alguém explorar a aplicação, não vira root no container.
RUN useradd --create-home app
COPY app ./app
COPY data ./data
COPY evals ./evals
COPY scripts ./scripts
# A pasta de cache precisa existir na imagem já com dono "app". Se não existir, o volume
# do docker-compose é criado com dono root e o modelo de embedding não consegue baixar.
RUN mkdir -p /home/app/.cache/fastembed && chown -R app:app /app /home/app/.cache
USER app

ENV PYTHONUNBUFFERED=1 \
    FASTEMBED_CACHE_PATH=/home/app/.cache/fastembed
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
# Carrega o banco se estiver vazio e sobe a API.
CMD ["sh", "-c", "python -m app.ingest --se-vazio && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
