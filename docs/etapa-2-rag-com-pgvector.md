# Etapa 2: RAG com embeddings e pgvector

## O problema

O cliente pergunta coisas que o Claude não sabe, porque são regras **desta** imobiliária:

> "Quais documentos preciso para alugar?"
> "Se eu sair antes do fim do contrato, pago multa?"

E também procura imóveis descrevendo o que quer, com palavras que não aparecem no anúncio:

> "algo com espaço para meu cachorro correr" → o anúncio diz "quintal amplo"

## O que esta etapa entrega

| Rota | O que faz | Usa Claude? |
|---|---|---|
| `POST /imoveis/buscar` | Busca imóveis por significado + filtros (preço, cidade, quartos, pet) | Não |
| `GET /imoveis/{codigo}` | Detalhe de um imóvel | Não |
| `POST /perguntas` | Responde dúvidas com base nos documentos da imobiliária, citando a fonte | Sim |

Dados fictícios em `data/`: 20 imóveis (`imoveis.json`) e 5 documentos de política (`documentos/*.md`) de uma imobiliária inventada, a "Imobiliária Horizonte".

## Conceitos

### 1. Embedding
Um modelo transforma texto em um vetor (uma lista de, por exemplo, 384 números). Textos com **significado** parecido viram vetores próximos, mesmo sem palavras em comum. A "proximidade" é medida pela **similaridade de cosseno** (o ângulo entre os vetores).

O Claude não gera embeddings, então o projeto tem três opções com a mesma interface (`app/embeddings.py`):

| Opção | Quando usar |
|---|---|
| `local` (padrão) | Modelo multilíngue gratuito que roda na sua máquina (fastembed). Bom para desenvolver |
| `voyage` | API da Voyage AI, a recomendação da Anthropic para produção |
| `hash` | Sem modelo e sem internet. Só pega semelhança de palavras. Usado nos testes e no CI |

Isso é o **padrão Strategy**: o resto do código chama `embedder.embed_consulta(...)` e não sabe qual está por trás.

### 2. Banco vetorial: por que pgvector
pgvector é uma extensão do Postgres que adiciona o tipo `vector` e o operador `<=>` (distância de cosseno). Escolhi ele em vez de um banco vetorial separado (Pinecone, Qdrant) porque:
- imóveis têm dados estruturados (preço, cidade, quartos) e o filtro e a busca vetorial acontecem **na mesma consulta SQL**;
- é um banco só para operar, fazer backup e monitorar;
- para milhões de vetores, o índice **HNSW** mantém a busca rápida.

### 3. Busca híbrida (filtro + significado)
Olhe `Repositorio.buscar_imoveis` em `app/db.py`:

```sql
SELECT *, 1 - (embedding <=> :vetor_da_consulta) AS similaridade
FROM imoveis
WHERE finalidade = 'aluguel' AND preco <= 4500 AND aceita_pet = true   -- exato
ORDER BY embedding <=> :vetor_da_consulta                              -- por significado
LIMIT 5
```

Regra de ouro: **o que é exato vai no WHERE, o que é subjetivo vai no vetor.** "Até 4.500 reais" não é uma questão de significado; um vetor não garante isso. "Espaço para cachorro correr" é.

### 4. RAG: Retrieval-Augmented Generation
Fluxo de `POST /perguntas` (`app/rag.py`):

1. **Retrieval**: a pergunta vira vetor; o pgvector devolve os 4 trechos de documento mais parecidos.
2. **Augmentation**: esses trechos entram no prompt, marcados com `<trecho fonte="...">`.
3. **Generation**: o Claude responde usando **só** os trechos, e devolve (com saída estruturada) a resposta, se encontrou ou não, e as fontes usadas.

### 5. Chunking (como dividir os documentos)
Cada seção `## ...` de um documento vira um trecho. E cada trecho leva junto o título do documento: `"Visitas e atendimento > Cancelamento\n..."`. Sem isso, um trecho chamado "Cancelamento" seria ambíguo (cancelamento de visita? de contrato?).

Trechos pequenos demais perdem contexto; grandes demais misturam assuntos e diluem o vetor. Dividir por seção é um bom começo quando os documentos são bem organizados.

### 6. Defesas contra alucinação
- O prompt manda responder só com os trechos e marcar `encontrou_resposta=false` quando não souber.
- Se nenhum trecho passa da similaridade mínima, **nem chamamos o Claude**: a resposta é "vou passar para um corretor". Economiza e evita invenção.
- Fontes que o Claude citar mas que não foram enviadas são descartadas no código.

### 7. Ingestão separada da consulta
`python -m app.ingest` lê os arquivos, gera os embeddings e grava no banco. Roda uma vez (ou quando os documentos mudam), não a cada pergunta. Em produção isso seria um job agendado ou disparado quando alguém edita um documento.

## Arquivos

| Arquivo | Papel |
|---|---|
| `app/embeddings.py` | As três opções de embedding |
| `app/db.py` | Schema SQL, inserção, busca híbrida e busca de trechos |
| `app/ingest.py` | Chunking e carga do banco |
| `app/rag.py` | Orquestra busca + Claude |
| `tests/test_rag.py` | Testes com Postgres real + pgvector |

## Como rodar

```bash
docker compose up -d db          # sobe Postgres com pgvector
python -m app.ingest             # carrega os dados (na 1ª vez baixa o modelo de embedding, ~220 MB)
uvicorn app.main:app --reload
```
