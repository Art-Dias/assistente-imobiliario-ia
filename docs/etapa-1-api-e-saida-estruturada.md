# Etapa 1: API com FastAPI + Claude lendo mensagens de clientes

## O problema

Uma imobiliária recebe dezenas de mensagens por dia no WhatsApp, todas em texto livre:

> "Oi, procuro apê de 3 quartos em Indaiatuba até 800 mil, preciso mudar mês que vem"

Antes de qualquer coisa, o sistema precisa **entender** a mensagem: o cliente quer comprar ou alugar? Que tipo de imóvel? Quanto pode pagar? É urgente?

## O que esta etapa entrega

Um endpoint `POST /mensagens/analisar` que recebe o texto e devolve um JSON **validado**:

```json
{
  "analise": {
    "intencao": "comprar",
    "tipo_imovel": "apartamento",
    "cidade": "Indaiatuba",
    "bairro": null,
    "quartos_min": 3,
    "orcamento_max_reais": 800000,
    "urgencia": "alta",
    "resumo": "Quer comprar apartamento de 3 quartos em Indaiatuba até 800 mil, mudança no próximo mês"
  },
  "uso": {"operacao": "analisar_mensagem", "modelo": "claude-opus-5-5", "tokens_entrada": 412, "tokens_saida": 96, "custo_usd": 0.003568, "latencia_ms": 1830.2}
}
```

## Conceitos

### 1. Saída estruturada (structured outputs)
O jeito ingênuo é pedir "responda em JSON" no prompt e torcer. Às vezes o modelo devolve texto antes do JSON, esquece um campo ou inventa outro.

Aqui o formato é **garantido**: o schema Pydantic `LeadAnalysis` (em `app/schemas.py`) vira um JSON Schema, e a API do Claude restringe a geração para que a resposta sempre siga esse schema. O SDK ainda valida e devolve um objeto Python pronto (`resposta.parsed_output`).

### 2. Enums em vez de texto livre
`intencao` só pode ser `comprar | alugar | agendar_visita | duvida_contrato | outro`. Isso permite que o resto do sistema tome decisões com `if` simples (na Etapa 3, o agente usa isso para escolher o caminho).

### 3. `null` em vez de inventar
O prompt de sistema diz "use null para o que o cliente não disse". Alucinação em dado estruturado é pior que em texto, porque parece confiável. Campos opcionais (`str | None`) deixam o modelo admitir que não sabe.

### 4. Isolar o LLM numa camada (`app/llm.py`)
A API (`app/main.py`) não importa o SDK da Anthropic. Ela recebe um `ClaudeClient` via **injeção de dependência** do FastAPI (`Depends(get_claude)`). Vantagens:
- nos testes, troco o Claude por um falso (`app.dependency_overrides`), sem gastar dinheiro nem precisar de internet;
- se um dia trocar de modelo ou de fornecedor, mudo um arquivo só.

### 5. Custo e latência em toda chamada
Cada chamada devolve um objeto `Uso` com tokens, custo em dólar e latência. LLM em produção é uma conta que cresce por mensagem, então medir desde o primeiro dia é obrigatório. (Na Etapa 5 isso vira um painel de monitoramento.)

### 6. Erros previsíveis
Erros do SDK (limite de taxa, credencial inválida, rede) viram `LLMError`, e a API devolve **HTTP 502** com uma mensagem amigável. Recusa do modelo (`stop_reason == "refusal"`) também vira erro explícito. O SDK já refaz sozinho erros temporários (`max_retries=3`).

### 7. `effort` e fallback
- `effort: low`: extrair campos de uma mensagem curta é tarefa simples, então o modelo "pensa" pouco. Mais barato e mais rápido.
- `fallbacks="default"`: se o modelo principal recusar por algum classificador de segurança, a própria API tenta de novo num modelo alternativo, dentro da mesma chamada.

## Arquivos

| Arquivo | Papel |
|---|---|
| `app/schemas.py` | Contratos de entrada/saída (Pydantic) |
| `app/llm.py` | Única camada que fala com o Claude. Calcula custo e trata erros |
| `app/main.py` | Rotas FastAPI |
| `app/config.py` | Configuração por variável de ambiente (`.env`) |
| `tests/test_api.py` | Testa a API com Claude falso |
| `tests/test_llm.py` | Testa a camada do Claude com um SDK falso (o que enviamos e como tratamos recusa) |

## Como rodar

```bash
uvicorn app.main:app --reload
# abra http://localhost:8000/docs e teste o POST /mensagens/analisar
```
