# Atalhos. Uso: make <comando>
.PHONY: setup db ingest api chat mcp test eval docker

setup:            ## cria o ambiente virtual e instala dependências
	python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

db:               ## sobe só o Postgres com pgvector
	docker compose up -d db

ingest:           ## carrega imóveis e documentos no banco
	.venv/bin/python -m app.ingest

api:              ## API em modo desenvolvimento (http://localhost:8000/docs)
	.venv/bin/uvicorn app.main:app --reload

chat:             ## conversa com o agente no terminal
	.venv/bin/python -m scripts.chat

mcp:              ## servidor MCP via HTTP (http://localhost:8001/mcp)
	.venv/bin/python -m app.mcp_server --http --port 8001

test:             ## testes (usam Claude falso e embeddings hash)
	EMBEDDINGS_PROVIDER=hash .venv/bin/pytest -q

eval:             ## eval de recuperação (grátis). Outras: extracao, respostas, todas
	.venv/bin/python -m evals.rodar recuperacao

docker:           ## sobe tudo em containers
	docker compose up --build
