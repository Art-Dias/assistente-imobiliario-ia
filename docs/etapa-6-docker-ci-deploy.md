# Etapa 6: Docker, CI e deploy

## O problema

"Na minha máquina funciona" não serve. Quem clonar o repositório precisa subir tudo com um comando, e cada mudança precisa ser testada automaticamente antes de entrar.

## O que esta etapa entrega

| Arquivo | Para quê |
|---|---|
| `Dockerfile` | Imagem da aplicação (API e servidor MCP usam a mesma) |
| `docker-compose.yml` | Sobe Postgres+pgvector, API e servidor MCP juntos |
| `.github/workflows/ci.yml` | A cada push: testes, eval de recuperação e build da imagem |
| `Makefile` | Atalhos (`make test`, `make chat`, `make docker`...) |

```bash
cp .env.example .env      # coloque sua ANTHROPIC_API_KEY
docker compose up --build
# API:  http://localhost:8000/docs     MCP: http://localhost:8001/mcp
```

## Conceitos

### 1. Dockerfile multi-stage
Duas etapas: a primeira instala as dependências; a final copia só o resultado. A imagem final fica menor e sem ferramentas de build.

### 2. Usuário sem privilégios
`USER app`: o processo não roda como root. Se alguém explorar uma falha na aplicação, não ganha controle total do container.

### 3. Ordem das camadas e cache
`requirements.txt` é copiado e instalado **antes** do código. Como o código muda muito mais que as dependências, o Docker reaproveita a camada pesada (pip install) e o rebuild leva segundos.

### 4. Healthcheck e ordem de subida
- O Postgres tem healthcheck (`pg_isready`). A API só sobe quando ele está saudável (`depends_on: condition: service_healthy`).
- A API tem healthcheck em `/health`. O servidor MCP só sobe depois da API, porque é ela que faz a carga inicial do banco.
- `python -m app.ingest --se-vazio`: a carga só acontece se o banco estiver vazio. Reiniciar o container não apaga os pedidos de visita.

### 5. Configuração por variável de ambiente
Nada de chave no código ou na imagem. `ANTHROPIC_API_KEY` vem do `.env` (que está no `.gitignore`) ou do painel do serviço de deploy. É o princípio "config no ambiente" do *12-factor app*.

### 6. CI no GitHub Actions
A cada push ou pull request:
1. Sobe um Postgres com pgvector como *service container*.
2. Roda os 40 testes com embeddings `hash` e Claude falso: **não precisa de chave nem gasta nada**.
3. Roda o eval de recuperação e **falha se hit@3 < 85%**. É um portão de qualidade: ninguém piora a busca sem perceber.
4. Faz o build da imagem Docker, para garantir que ela continua construindo.

## Deploy (quando quiser colocar no ar)

O projeto é um container comum + um Postgres com pgvector. Caminho mais simples, todos com plano gratuito ou barato:

| Peça | Opções |
|---|---|
| Banco com pgvector | Neon, Supabase ou Render Postgres (todos suportam `CREATE EXTENSION vector`) |
| API (container) | Render, Railway ou Fly.io apontando para o `Dockerfile` |

Passos gerais:
1. Crie o banco e copie a *connection string* para `DATABASE_URL`.
2. Crie o serviço web a partir do repositório no GitHub (ele detecta o `Dockerfile`).
3. Configure as variáveis: `ANTHROPIC_API_KEY`, `DATABASE_URL`, `EMBEDDINGS_PROVIDER` (`voyage` com `VOYAGE_API_KEY` é o mais leve para servidor pequeno; `local` precisa de ~1 GB de RAM).
4. Na primeira subida o container carrega o banco sozinho.

**Atenção antes de deixar público:** a API não tem autenticação nem limite de requisições. Qualquer um que achar a URL gasta a sua chave. Para uma demo pública, coloque um limite de gastos no console da Anthropic e proteja as rotas (por exemplo, com uma chave no cabeçalho), ou só ligue o serviço na hora de mostrar.
