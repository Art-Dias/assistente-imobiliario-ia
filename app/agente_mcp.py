"""Etapa 4 (parte 2): um agente *autônomo* que usa o servidor MCP.

Diferente do grafo da Etapa 3 (onde o código decide o caminho), aqui o Claude
recebe a lista de ferramentas do servidor MCP e decide sozinho quais chamar,
em loop, até ter a resposta:

    1. manda a conversa + ferramentas para o Claude
    2. se ele pedir ferramentas (stop_reason == "tool_use"), executa no servidor MCP
    3. devolve os resultados e volta ao passo 1
    4. quando ele parar de pedir ferramentas, a resposta final está pronta

Rodar (precisa do banco carregado e da chave da API):
    python -m app.agente_mcp "Tenho um cachorro e quero alugar uma casa em Campinas até 4.500"
"""
import asyncio
import json
import sys

import anthropic
from mcp import Client
from mcp.server.mcpserver import MCPServer

from .config import get_settings

SYSTEM = """Você é atendente da Imobiliária Horizonte (empresa fictícia), respondendo pelo WhatsApp.
Use as ferramentas para buscar imóveis e consultar políticas. Nunca invente imóvel, preço ou regra.
Antes de registrar_visita, confirme com o cliente o imóvel e o período.
Responda em português, cordial e curto (no máximo 8 linhas)."""

MAX_VOLTAS = 8  # limite de segurança: o loop nunca roda para sempre


def ferramentas_para_claude(tools) -> list[dict]:
    """Converte as ferramentas MCP para o formato de tools da API do Claude."""
    return [{"name": t.name, "description": t.description or "", "input_schema": t.input_schema} for t in tools]


def resultado_em_texto(resultado) -> str:
    if resultado.structured_content is not None:
        return json.dumps(resultado.structured_content, ensure_ascii=False, default=str)
    return "\n".join(getattr(c, "text", "") for c in resultado.content)


async def perguntar(servidor: MCPServer | str, pergunta: str, claude: anthropic.Anthropic | None = None,
                    model: str | None = None) -> dict:
    claude = claude or anthropic.Anthropic(max_retries=3)
    model = model or get_settings().model
    mensagens = [{"role": "user", "content": pergunta}]
    chamadas = []

    async with Client(servidor) as mcp:
        tools = ferramentas_para_claude((await mcp.list_tools()).tools)
        for _ in range(MAX_VOLTAS):
            resposta = claude.messages.create(
                model=model,
                max_tokens=16000,
                system=SYSTEM,
                tools=tools,
                messages=mensagens,
                output_config={"effort": "medium"},
            )
            # O conteúdo inteiro volta para o histórico (inclui blocos de raciocínio e tool_use).
            mensagens.append({"role": "assistant", "content": resposta.content})

            if resposta.stop_reason != "tool_use":
                texto = "".join(b.text for b in resposta.content if b.type == "text")
                return {"resposta": texto, "ferramentas_chamadas": chamadas, "stop_reason": resposta.stop_reason}

            resultados = []
            for bloco in resposta.content:
                if bloco.type != "tool_use":
                    continue
                r = await mcp.call_tool(bloco.name, bloco.input)
                chamadas.append({"ferramenta": bloco.name, "argumentos": bloco.input, "erro": r.is_error})
                resultados.append({
                    "type": "tool_result",
                    "tool_use_id": bloco.id,
                    "content": resultado_em_texto(r),
                    "is_error": r.is_error,
                })
            # Todos os resultados vão juntos numa única mensagem do usuário.
            mensagens.append({"role": "user", "content": resultados})

    return {"resposta": "Não consegui concluir o atendimento. Vou chamar um corretor.",
            "ferramentas_chamadas": chamadas, "stop_reason": "limite_de_voltas"}


if __name__ == "__main__":
    from .mcp_server import servidor_padrao

    pergunta = " ".join(sys.argv[1:]) or "Quero alugar uma casa com quintal em Campinas, tenho um cachorro."
    r = asyncio.run(perguntar(servidor_padrao(), pergunta))
    for c in r["ferramentas_chamadas"]:
        print(f"  -> {c['ferramenta']}({json.dumps(c['argumentos'], ensure_ascii=False)})")
    print(f"\n{r['resposta']}")
