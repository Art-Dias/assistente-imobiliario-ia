# Etapa 4: servidor MCP (e um agente autônomo que o usa)

## O problema

A busca de imóveis e as políticas da imobiliária estão presas dentro da nossa API. E se o corretor quiser perguntar ao Claude Desktop "quais casas para alugar em Campinas aceitam pet?" Ou se outro time quiser plugar esses dados num agente deles? Sem um padrão, cada integração é código novo.

## O que esta etapa entrega

1. **Servidor MCP** (`app/mcp_server.py`) com:
   - 4 **ferramentas**: `buscar_imoveis`, `detalhes_imovel`, `consultar_politicas`, `registrar_visita`
   - 2 **recursos**: a lista de documentos e o conteúdo de cada um (`imobiliaria://documentos/{nome}`)
   - 1 **prompt**: `atendimento_whatsapp`, uma instrução pronta de atendimento
2. **Agente autônomo** (`app/agente_mcp.py`): o Claude recebe as ferramentas do servidor e decide sozinho quais chamar.

## Conceitos

### 1. O que é MCP
**Model Context Protocol** é um padrão aberto (criado pela Anthropic, hoje adotado por vários fornecedores) para conectar LLMs a ferramentas e dados. Pense nele como o "USB-C das IAs": eu escrevo o servidor uma vez, e qualquer cliente MCP usa (Claude Desktop, Claude Code, Cursor, VS Code, ou um agente meu).

Três tipos de coisa que um servidor expõe:

| Tipo | Quem decide usar | Exemplo aqui |
|---|---|---|
| **Tool** (ferramenta) | O modelo | `buscar_imoveis(consulta, cidade, preco_max...)` |
| **Resource** (recurso) | A aplicação/usuário | `imobiliaria://documentos/visitas-e-atendimento.md` |
| **Prompt** | O usuário | `atendimento_whatsapp` |

### 2. A descrição da ferramenta é o "prompt" dela
O modelo escolhe uma ferramenta lendo nome, docstring e tipos dos parâmetros. Por isso as docstrings dizem coisas como "Cidades disponíveis: Indaiatuba, Campinas, Itu" e "Só chame registrar_visita depois que o cliente confirmar". O SDK do MCP gera o JSON Schema dos parâmetros a partir das anotações de tipo do Python, e o retorno (modelos Pydantic) vira **saída estruturada**.

### 3. Erros que o modelo consegue corrigir
Se o modelo pede `detalhes_imovel("IMV-999")`, o servidor levanta `ToolError("Imóvel IMV-999 não existe. Use buscar_imoveis para achar códigos válidos.")`. Essa mensagem volta para o modelo, que pode se corrigir sozinho. Qualquer outra exceção vira um erro genérico, sem vazar detalhes internos.

### 4. O servidor não chama o Claude
Quem raciocina é o cliente. O servidor só dá acesso a dados e ações. É barato, determinístico e fácil de testar. Reaproveita tudo da Etapa 2 (`ServicoRAG`, `Repositorio`).

### 5. Transportes
- **stdio**: o cliente inicia o servidor como subprocesso e conversa pela entrada/saída padrão. É como o Claude Desktop e o Claude Code usam servidores locais.
- **Streamable HTTP**: o servidor roda como serviço web em `/mcp`. É o jeito de expor para clientes remotos.

### 6. Agente autônomo × workflow (Etapa 3)
Em `app/agente_mcp.py`, o loop é o clássico de *tool use*:

```
Claude recebe pergunta + ferramentas
  └─ pede ferramenta(s)? → executa no MCP → devolve resultados → repete
  └─ respondeu com texto? → fim
```

Com um limite de 8 voltas para nunca rodar para sempre. Comparando:

| | Workflow (Etapa 3) | Agente autônomo (Etapa 4) |
|---|---|---|
| Quem escolhe o próximo passo | O código | O modelo |
| Previsibilidade e custo | Altos / baixo | Menor / maior |
| Flexibilidade | Só os caminhos previstos | Combina ferramentas de jeitos novos |
| Bom para | Atendimento padronizado em escala | Perguntas abertas, uso interno pelo corretor |

## Como usar

### No Claude Desktop ou Claude Code
Adicione ao arquivo de configuração de servidores MCP (no Claude Code: `claude mcp add`):

```json
{
  "mcpServers": {
    "imobiliaria": {
      "command": "/caminho/do/projeto/.venv/bin/python",
      "args": ["-m", "app.mcp_server"],
      "cwd": "/caminho/do/projeto"
    }
  }
}
```

Depois pergunte: "Quais casas para alugar em Campinas aceitam cachorro?"

### Como serviço HTTP
```bash
python -m app.mcp_server --http --port 8001   # endpoint: http://localhost:8001/mcp
```

### Agente autônomo no terminal
```bash
python -m app.agente_mcp "Tenho um cachorro e quero alugar uma casa em Campinas até 4.500"
#   -> buscar_imoveis({"consulta": "casa com quintal", "cidade": "Campinas", ...})
#   -> consultar_politicas({"pergunta": "animais de estimação"})
# resposta final...
```

## Testes (`tests/test_mcp.py`)
Um **cliente MCP de verdade** conecta no servidor em memória e chama as ferramentas, lê os recursos e lista os prompts. O agente autônomo é testado com um Claude falso que pede uma ferramenta: o teste confere que as ferramentas do MCP foram oferecidas ao modelo e que o resultado voltou ligado ao `tool_use_id` certo.
