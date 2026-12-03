# Assistente de IA para Imobiliária

Atendimento de WhatsApp para uma imobiliária, feito com **Claude**, **RAG com pgvector**, **agente em LangGraph**, **servidor MCP**, **evals** e **Docker**.

> A imobiliária ("Imobiliária Horizonte"), os imóveis e as políticas são **fictícios**.

![CI](../../actions/workflows/ci.yml/badge.svg)

## O que ele faz

Um cliente manda mensagens como faria no WhatsApp:

```
você > oi, quero alugar uma casa em Campinas, tenho um cachorro, até 4.500
assistente > Oi! Separei duas opções em Campinas que aceitam pet:
             • IMV-008, Jardim Chapadão: casa 3 quartos com quintal amplo, R$ 4.200
             • IMV-006, Cambuí: apê 2 quartos com piscina, R$ 3.800
             Quer agendar uma visita?
   [rota=buscar_imoveis | custo=US$ 0.0071 | imóveis=IMV-008, IMV-006]

você > e com 3 quartos?
   [continua em Campinas, aluguel e até 4.500, agora com 3+ quartos: o agente lembra]

você > se eu sair antes do fim do contrato pago multa?
assistente > Paga sim: 3 aluguéis, proporcional ao tempo que falta...
   [rota=responder_duvida | fontes=locacao-contrato-e-regras.md]

você > quero visitar a IMV-008 sábado de manhã
assistente > Pedido registrado! Um corretor confirma o horário com você.
   [rota=agendar_visita]
```

*(Exemplo ilustrativo; o texto exato varia a cada execução.)*

## Arquitetura

![Arquitetura](docs/img/arquitetura.png)

## Capturas

**API documentada automaticamente (Swagger, em `/docs`)**

![Swagger](docs/img/swagger.png)

**Busca híbrida: filtros exatos no SQL + significado no pgvector**

![Busca semântica](docs/img/busca-semantica.png)

**Evals medindo a qualidade da busca**

![Evals](docs/img/evals-recuperacao.png)

**40 testes automatizados (Claude falso, banco real)**

![Testes](docs/img/testes.png)

## Etapas

Cada etapa é um commit e tem um documento com os conceitos e as decisões técnicas.

| # | Etapa | Conceitos | Documento |
|---|---|---|---|
| 1 | API + Claude com saída estruturada | Structured outputs, contratos com Pydantic, isolar o LLM numa camada, custo por chamada | [etapa-1](docs/etapa-1-api-e-saida-estruturada.md) |
| 2 | RAG com embeddings e pgvector | Embeddings, similaridade de cosseno, busca híbrida (SQL + vetor), chunking, HNSW, defesas contra alucinação | [etapa-2](docs/etapa-2-rag-com-pgvector.md) |
| 3 | Agente com LangGraph | Grafo de estados, roteamento por intenção, reducers, memória com checkpointer | [etapa-3](docs/etapa-3-agente-langgraph.md) |
| 4 | Servidor MCP | Tools, resources e prompts; erros que o modelo corrige; agente autônomo × workflow | [etapa-4](docs/etapa-4-servidor-mcp.md) |
| 5 | Evals e monitoramento | Teste × eval, hit@k e MRR, LLM-as-judge, custo e latência p95 por operação | [etapa-5](docs/etapa-5-evals-e-monitoramento.md) |
| 6 | Docker, CI e deploy | Multi-stage, healthchecks, CI sem custo de API, portão de qualidade | [etapa-6](docs/etapa-6-docker-ci-deploy.md) |

## Como rodar

Pré-requisitos: Python 3.12+, Docker, e uma credencial da API do Claude (rode `ant auth login` ou defina `ANTHROPIC_API_KEY` no `.env`).

```bash
cp .env.example .env          # coloque sua chave
make setup                    # cria .venv e instala dependências
make db                       # Postgres + pgvector no Docker
make ingest                   # carrega imóveis e documentos (1ª vez baixa o modelo de embedding)
make chat                     # conversa com o agente no terminal
make api                      # ou a API em http://localhost:8000/docs
```

Tudo em containers: `docker compose up --build`.

**Windows?** Veja o [guia para Windows](docs/windows.md) (Docker Desktop).

### Rotas

| Rota | Etapa | O que faz |
|---|---|---|
| `POST /mensagens/analisar` | 1 | Extrai intenção e dados de uma mensagem |
| `POST /imoveis/buscar` | 2 | Busca semântica + filtros (sem Claude) |
| `GET /imoveis/{codigo}` | 2 | Detalhe de um imóvel |
| `POST /perguntas` | 2 | Dúvida sobre políticas, respondida com RAG e fonte |
| `POST /agente/mensagem` | 3 | O agente completo, com memória por telefone |
| `GET /metricas` | 5 | Custo, latência e erros das chamadas ao Claude |

Servidor MCP: `python -m app.mcp_server` (stdio, para Claude Desktop/Code) ou `make mcp` (HTTP). Veja a [etapa 4](docs/etapa-4-servidor-mcp.md).

## Testes e evals

```bash
make test                               # 40 testes, sem gastar API (Claude falso, banco real)
python -m evals.rodar recuperacao       # qualidade da busca (grátis)
python -m evals.rodar todas             # inclui extração e respostas julgadas por LLM (gasta alguns centavos)
```

## Decisões de projeto

- **Workflow antes de agente autônomo.** O LLM entende e escreve; o código decide o caminho. Previsível e barato. O agente autônomo existe (via MCP) para perguntas abertas.
- **pgvector em vez de banco vetorial separado.** Filtros estruturados e busca semântica na mesma consulta, um banco só para operar.
- **Saída estruturada em todo lugar.** Nenhum JSON é "parseado na esperança".
- **Medir antes de otimizar.** Evals separados por etapa (recuperação, extração, resposta) e custo registrado em toda chamada.
- **Testes sem custo.** Claude falso e embeddings `hash` no CI; a qualidade real é medida pelos evals.

## Estrutura

```
app/
  main.py          rotas FastAPI, log estruturado
  llm.py           única camada que fala com o Claude
  schemas.py       contratos Pydantic
  embeddings.py    local | voyage | hash
  db.py            Postgres + pgvector, busca híbrida, métricas
  ingest.py        chunking e carga
  rag.py           busca + geração com fonte
  agente.py        grafo LangGraph
  mcp_server.py    servidor MCP
  agente_mcp.py    agente autônomo usando o MCP
data/              imóveis e políticas fictícios
evals/             conjuntos de avaliação e o script que mede
tests/             testes automatizados
docs/              uma explicação por etapa
```

## Stack

Python 3.13 · FastAPI · Claude (Anthropic SDK) · PostgreSQL 16 + pgvector · fastembed / Voyage AI · LangGraph · MCP Python SDK · pytest · Docker · GitHub Actions
