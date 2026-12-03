# Etapa 5: evals e monitoramento

## O problema

Os testes das etapas anteriores provam que o **código** funciona, usando um Claude falso. Eles não dizem nada sobre a **qualidade**: o Claude extrai o orçamento certo? A busca traz o documento certo? A resposta inventa regra?

E em produção: quanto estamos gastando por dia? Qual operação é mais lenta? A taxa de erro subiu?

## O que esta etapa entrega

1. **Evals** (`evals/`): 60 casos em 4 conjuntos, um script que mede a qualidade e salva o resultado.
2. **Monitoramento**: toda chamada ao Claude (sucesso ou erro) é gravada na tabela `llm_chamadas`, e `GET /metricas` mostra custo, latência p50/p95 e taxa de erro por operação.
3. **Log estruturado**: cada requisição HTTP gera uma linha JSON com `request_id`, rota, status e duração. O `x-request-id` volta no cabeçalho da resposta.

## Parte 1: evals

### Teste × eval
| | Teste (pytest) | Eval |
|---|---|---|
| Pergunta | "Meu código faz o que deveria?" | "O sistema responde bem?" |
| Resultado | Passa ou falha | Uma nota (ex.: 87%) |
| LLM | Falso | Real |
| Custo | Zero | Gasta tokens (exceto recuperação) |
| Quando roda | A cada commit | Ao mudar prompt, modelo, chunking ou embedding |

### As três suítes

| Suíte | Dados | Métrica | Usa Claude? |
|---|---|---|---|
| `recuperacao` | 22 perguntas → documento certo; 12 buscas → imóvel certo | **hit@1, hit@3, MRR** | Não |
| `extracao` | 16 mensagens de WhatsApp → campos esperados | **acurácia por campo** e % de casos 100% certos | Sim |
| `respostas` | 10 perguntas com resposta de referência (3 fora do escopo) | **% corretas**, **% fiéis aos documentos**, **% que admitiu não saber** | Sim (+ juiz) |

### Métricas de recuperação
- **hit@k**: em quantos % das perguntas o item certo apareceu entre os k primeiros.
- **MRR** (Mean Reciprocal Rank): média de 1/posição. Certo em 1º vale 1, em 2º vale 0,5, ausente vale 0. Premia trazer o certo no topo.

Medir a recuperação **separado** da geração é essencial: se a resposta final está errada, eu sei se o problema foi a busca (não trouxe o trecho) ou o modelo (tinha o trecho e errou).

### LLM-as-judge
Na suíte `respostas`, um segundo Claude (o "juiz") recebe a pergunta, os trechos, uma resposta de referência escrita por humano e a resposta do sistema, e devolve (com saída estruturada) `correta`, `fiel_aos_documentos` e uma justificativa. Para que funcione bem:
- critérios **binários e objetivos** (sim/não), não "nota de 1 a 10";
- **resposta de referência** para comparar, em vez de "julgue se está boa";
- ler as justificativas de vez em quando e conferir se o juiz concorda com um humano.

### Resultado real (com o embedder `hash`, sem semântica)

```
recuperação de documentos: hit@1 86%  hit@3 91%  MRR 0.89
recuperação de imóveis:    hit@1 75%  hit@3 92%  MRR 0.83
```

As falhas são exatamente casos de **paráfrase**: "quanto preciso **ganhar**" não acha "**renda** mínima"; "**armazém** para transportadora" não acha "**galpão**". Um embedder semântico deve resolver isso. Para comparar, rode a mesma suíte com `EMBEDDINGS_PROVIDER=local`.

### Portão de qualidade no CI
`tests/test_evals.py::test_busca_nao_piorou` roda a suíte de recuperação a cada commit (de graça, sem Claude). Se alguém mudar o chunking e a qualidade cair abaixo do mínimo, o build quebra.

## Parte 2: monitoramento

### O que é gravado
`ClaudeClient` recebe uma função `registrar`. Toda chamada, inclusive as que falham, vira uma linha em `llm_chamadas`: operação, modelo, tokens, custo, latência e erro. Se o registro falhar (banco fora do ar), o atendimento **não** cai: o erro só vai para o log.

### `GET /metricas?horas=24`
```json
{
  "janela_horas": 24,
  "custo_total_usd": 0.0412,
  "chamadas": 18,
  "por_operacao": [
    {"operacao": "redigir_resposta", "chamadas": 8, "custo_medio_usd": 0.0031,
     "latencia_p50_ms": 2100, "latencia_p95_ms": 3900, "taxa_erro": 0.0}
  ]
}
```
Por que **p95** e não média? Porque a média esconde os clientes que esperaram muito. p95 = "95% das chamadas foram mais rápidas que isso".

### O que eu adicionaria em produção
Alertas (custo diário acima de X, taxa de erro acima de 5%), um painel no Grafana lendo a tabela, e tracing com OpenTelemetry para ver o caminho de cada mensagem pelo grafo.

## Como rodar

```bash
python -m evals.rodar recuperacao              # grátis
python -m evals.rodar extracao --limite 5      # poucos centavos
python -m evals.rodar todas                    # tudo; o custo aparece no final
# resultado completo em evals/resultados/<data>-<suite>.json
```
