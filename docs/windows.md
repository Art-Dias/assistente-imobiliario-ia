# Rodar no Windows

## E o Laragon?

O Laragon é ótimo para PHP (Apache/Nginx + MySQL + PHP). Este projeto é **Python** (FastAPI) com **PostgreSQL + pgvector**, e o Laragon não traz nenhum dos dois prontos. Dá para forçar, mas instalar a extensão pgvector no Postgres do Windows na mão é trabalhoso e cheio de erro.

O caminho simples é o **Docker Desktop**: ele sobe o banco com pgvector e a API em containers, iguais aos do CI. Você não instala Python nem Postgres.

## Caminho principal: Docker Desktop (recomendado)

1. Instale o [Docker Desktop](https://www.docker.com/products/docker-desktop/) e abra ele (precisa estar rodando, com o ícone da baleia na barra de tarefas). Na instalação, deixe marcada a opção de usar o **WSL 2**.
2. Baixe o projeto (o .zip ou `git clone https://github.com/Art-Dias/assistente-imobiliario-ia.git`).
3. Abra o **PowerShell** dentro da pasta do projeto e crie o `.env`:
   ```powershell
   copy .env.example .env
   notepad .env      # troque coloque-sua-chave-aqui pela sua ANTHROPIC_API_KEY
   ```
4. Suba tudo:
   ```powershell
   docker compose up --build
   ```
   Na primeira vez demora alguns minutos (baixa as imagens e o modelo de embedding). Quando aparecer `Uvicorn running on http://0.0.0.0:8000`, está pronto.
5. Abra no navegador: **http://localhost:8000/docs**. Teste o `POST /imoveis/buscar` (não gasta API) e depois o `POST /agente/mensagem`.

Comandos úteis (num segundo PowerShell, com o primeiro ainda rodando):

```powershell
docker compose exec api python -m scripts.chat                 # conversar com o agente no terminal
docker compose exec api python -m evals.rodar recuperacao      # eval da busca (grátis)
docker compose exec api python -m evals.rodar todas            # todos os evals (gasta alguns centavos)
docker compose down                                            # desligar tudo
```

O servidor MCP sobe junto em **http://localhost:8001/mcp**.

## Caminho alternativo: Python no Windows + só o banco no Docker

Bom para mexer no código no VS Code com recarga automática.

1. Instale o **Python 3.12 ou 3.13** (python.org, marque "Add Python to PATH") e o Docker Desktop.
2. No PowerShell, na pasta do projeto:
   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1          # se der erro de permissão: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
   pip install -r requirements.txt
   copy .env.example .env               # e coloque sua chave
   docker compose up -d db              # só o Postgres com pgvector
   python -m app.ingest                 # carrega os dados
   uvicorn app.main:app --reload        # http://localhost:8000/docs
   ```
3. Testes: `$env:EMBEDDINGS_PROVIDER="hash"; pytest -q`

O `Makefile` não funciona no PowerShell puro; use os comandos acima (são os mesmos que estão dentro dele).

## Problemas comuns

| Sintoma | Solução |
|---|---|
| `docker: command not found` ou erro de conexão | O Docker Desktop não está aberto. Abra e espere a baleia ficar parada |
| Porta 5432 ocupada | Algum Postgres já roda na máquina (o do Laragon, por exemplo). Pare ele, ou troque `"5432:5432"` por `"5433:5432"` no `docker-compose.yml` e use a porta 5433 no `DATABASE_URL` |
| Porta 8000 ocupada | Troque `"8000:8000"` por `"8080:8000"` e abra http://localhost:8080/docs |
| `502 Credencial da API do Claude não configurada` | Falta a `ANTHROPIC_API_KEY` no `.env`. Depois de editar, rode `docker compose up` de novo |
