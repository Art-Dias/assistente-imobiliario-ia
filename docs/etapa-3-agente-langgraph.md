# Etapa 3: agente de atendimento com LangGraph

## O problema

Até aqui temos peças soltas: uma rota que entende a mensagem, uma que busca imóveis e uma que responde dúvidas. Um cliente real no WhatsApp não sabe disso. Ele manda:

1. "Oi, quero alugar uma casa em Campinas, tenho um cachorro"
2. "e com 3 quartos?"
3. "quero visitar o IMV-008 sábado de manhã"
4. "se eu sair antes do contrato pago multa?"

Precisamos de **uma** porta de entrada que decida o que fazer a cada mensagem e **lembre** da conversa.

## O que esta etapa entrega

- `POST /agente/mensagem` com `{telefone, mensagem}`: o agente responde, e lembra do histórico daquele telefone.
- `python -m scripts.chat`: conversa com o agente no terminal (ótimo para gravar a demo).
- Pedidos de visita gravados na tabela `visitas` do Postgres.

## O grafo

```mermaid
graph TD;
    START([início]) --> analisar
    analisar -.comprar / alugar.-> buscar_imoveis
    analisar -.agendar_visita.-> agendar_visita
    analisar -.duvida_contrato.-> responder_duvida
    analisar -.outro.-> redigir_resposta
    buscar_imoveis --> redigir_resposta
    agendar_visita --> redigir_resposta
    redigir_resposta --> END([fim])
    responder_duvida --> END
```

| Nó | O que faz | Usa Claude? |
|---|---|---|
| `analisar` | Etapa 1: extrai intenção e dados, já sabendo o perfil anterior do cliente | Sim |
| `buscar_imoveis` | Etapa 2: busca híbrida com os filtros do perfil acumulado | Não |
| `agendar_visita` | Acha o código do imóvel (na mensagem ou na última sugestão) e grava no banco | Não |
| `responder_duvida` | Etapa 2: RAG nos documentos, com fonte | Sim |
| `redigir_resposta` | Escreve a mensagem final de WhatsApp com base no que os nós levantaram | Sim |

## Conceitos

### 1. O que é LangGraph
Uma biblioteca para montar fluxos com LLM como um **grafo de estados**: nós são funções Python, arestas dizem qual nó roda depois, e um **estado** compartilhado (um dicionário tipado) passa de nó em nó. Cada nó lê o estado e devolve só o que mudou.

### 2. Workflow, não agente "solto"
Existem dois estilos:
- **Agente autônomo**: o LLM recebe ferramentas e decide sozinho o que chamar, em loop.
- **Workflow**: o LLM classifica e escreve, mas **o código decide o caminho**.

Aqui escolhi workflow. A função `escolher_rota` é um dicionário simples de intenção → nó. Vantagens: previsível, barato (no máximo 2 chamadas ao Claude por mensagem), fácil de testar e de explicar para o dono da imobiliária. O estilo autônomo aparece na Etapa 4, quando o próprio Claude usa as ferramentas via MCP.

### 3. Estado e reducers
`Estado` em `app/agente.py` é um `TypedDict`. Dois campos usam `Annotated[list, operator.add]`: `historico` e `custos`. Isso é um **reducer**: em vez de sobrescrever, o LangGraph **soma** as listas. Os outros campos são sobrescritos a cada nó.

### 4. Memória com checkpointer
O grafo é compilado com um `checkpointer`. Cada telefone vira uma `thread_id`. Depois de cada mensagem, o LangGraph salva o estado; na próxima mensagem do mesmo telefone, carrega de volta.

O campo `perfil` acumula o que já sabemos (cidade, finalidade, orçamento, quartos). Na mensagem "e com 3 quartos?", o Claude recebe o perfil como contexto e o código mescla: o que é novo sobrescreve, o que o cliente não repetiu é mantido. Resultado: a busca continua em Campinas, para aluguel, agora com 3+ quartos.

`InMemorySaver` guarda na memória do processo (some ao reiniciar). Em produção, troca-se por `PostgresSaver` (pacote `langgraph-checkpoint-postgres`) apontando para o mesmo banco. É uma linha.

### 5. Separar "levantar dados" de "escrever"
Os nós do meio não escrevem texto para o cliente; eles levantam fatos (imóveis, visita registrada). Só `redigir_resposta` escreve, recebendo esses fatos num JSON e com a regra "nunca invente imóvel, preço ou horário". Isso reduz alucinação: o Claude escreve sobre dados que o código buscou.

### 6. Escalar para humano
`precisa_humano` aparece na resposta quando o cliente pede uma pessoa, reclama, quer negociar, ou quando o RAG não achou a resposta. Num sistema real, isso dispararia um alerta para o corretor.

## Arquivos

| Arquivo | Papel |
|---|---|
| `app/agente.py` | O grafo, o estado e a função `conversar` |
| `app/llm.py` | Ganhou `redigir_resposta` e o parâmetro `contexto` na análise |
| `app/db.py` | Tabela `visitas` |
| `scripts/chat.py` | Chat no terminal |
| `tests/test_agente.py` | Rotas, memória, isolamento entre telefones, visita |
