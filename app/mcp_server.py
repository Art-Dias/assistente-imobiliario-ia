"""Etapa 4: servidor MCP da imobiliária.

MCP (Model Context Protocol) é um padrão aberto para expor ferramentas e dados a
qualquer aplicação com LLM: Claude Desktop, Claude Code, IDEs, ou o seu próprio agente.
Você escreve o servidor uma vez; qualquer cliente MCP passa a usá-lo.

Aqui o servidor expõe:
- Ferramentas (tools): ações que o modelo pode chamar (buscar imóveis, registrar visita...).
- Recursos (resources): dados que o cliente pode ler (os documentos de política).
- Prompts: um modelo de instrução pronto para o atendimento.

Rodar:
    python -m app.mcp_server                      # stdio (Claude Desktop / Claude Code)
    python -m app.mcp_server --http --port 8001   # HTTP (streamable-http) em /mcp

Erros: ToolError vira uma mensagem de erro que o modelo LÊ e pode corrigir
(ex.: "imóvel não existe, use buscar_imoveis"). Qualquer outra exceção vira um erro
genérico, sem vazar detalhes internos.

Este servidor não chama o Claude. Quem raciocina é o cliente; o servidor só dá
acesso aos dados. Por isso ele é barato e determinístico.
"""
import argparse
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceNotFoundError, ToolError
from pydantic import BaseModel

from .config import get_settings
from .db import Repositorio
from .embeddings import criar_embedder
from .rag import ServicoRAG
from .schemas import Finalidade, FiltrosImovel, Imovel, Trecho

class Visita(BaseModel):
    id: int
    telefone: str
    codigo: str
    preferencia: str
    status: str


DOCUMENTOS = Path(__file__).resolve().parent.parent / "data" / "documentos"


def criar_servidor(rag: ServicoRAG) -> MCPServer:
    mcp = MCPServer(
        name="imobiliaria-horizonte",
        title="Imobiliária Horizonte (fictícia)",
        version="0.4.0",
        instructions=(
            "Ferramentas de uma imobiliária fictícia. Use buscar_imoveis para encontrar imóveis, "
            "detalhes_imovel para ver um imóvel pelo código (ex.: IMV-001), consultar_politicas para "
            "regras de locação, compra e visitas, e registrar_visita só depois que o cliente confirmar."
        ),
    )
    repo = rag.repo

    @mcp.tool()
    def buscar_imoveis(
        consulta: str,
        finalidade: Finalidade | None = None,
        cidade: str | None = None,
        quartos_min: int | None = None,
        preco_max: float | None = None,
        aceita_pet: bool | None = None,
        limite: int = 5,
    ) -> list[Imovel]:
        """Busca imóveis por descrição em linguagem natural, com filtros opcionais.

        consulta: o que o cliente quer, em palavras (ex.: "casa com quintal para cachorro").
        finalidade: "venda" ou "aluguel". preco_max: em reais (aluguel mensal ou preço de venda).
        Cidades disponíveis: Indaiatuba, Campinas, Itu.
        """
        filtros = FiltrosImovel(finalidade=finalidade, cidade=cidade, quartos_min=quartos_min,
                                preco_max=preco_max, aceita_pet=aceita_pet)
        return rag.buscar_imoveis(consulta, filtros, min(max(limite, 1), 20))

    @mcp.tool()
    def detalhes_imovel(codigo: str) -> Imovel:
        """Todos os dados de um imóvel pelo código, por exemplo IMV-008."""
        imovel = repo.obter_imovel(codigo)
        if imovel is None:
            raise ToolError(f"Imóvel {codigo} não existe. Use buscar_imoveis para achar códigos válidos.")
        return imovel

    @mcp.tool()
    def consultar_politicas(pergunta: str) -> list[Trecho]:
        """Busca nas políticas da imobiliária (documentos, garantias, multa, reajuste, financiamento,
        visitas, taxas) os trechos mais relevantes para a pergunta. Responda ao cliente só com base neles."""
        return rag.buscar_trechos(pergunta)

    @mcp.tool()
    def registrar_visita(telefone: str, codigo: str, preferencia: str) -> Visita:
        """Registra um pedido de visita. Um corretor confirma o horário depois.

        Só chame depois que o cliente confirmar o imóvel e o período desejado.
        preferencia: dia e período pedidos pelo cliente (ex.: "sábado de manhã").
        """
        if repo.obter_imovel(codigo) is None:
            raise ToolError(f"Imóvel {codigo} não existe.")
        return Visita(**repo.registrar_visita(telefone, codigo, preferencia))

    @mcp.resource("imobiliaria://documentos", mime_type="application/json")
    def listar_documentos() -> list[str]:
        """Lista os documentos de política disponíveis."""
        return sorted(p.name for p in DOCUMENTOS.glob("*.md"))

    @mcp.resource("imobiliaria://documentos/{nome}", mime_type="text/markdown")
    def ler_documento(nome: str) -> str:
        """Conteúdo completo de um documento de política."""
        caminho = DOCUMENTOS / nome
        if caminho.parent != DOCUMENTOS or not caminho.is_file():
            raise ResourceNotFoundError(f"Documento {nome} não encontrado")
        return caminho.read_text(encoding="utf-8")

    @mcp.prompt()
    def atendimento_whatsapp(mensagem_do_cliente: str) -> str:
        """Instrução pronta para atender um cliente usando as ferramentas deste servidor."""
        return (
            "Você é atendente da Imobiliária Horizonte (fictícia). Responda em português, curto, "
            "como no WhatsApp. Use as ferramentas para buscar imóveis e políticas; nunca invente "
            "imóvel, preço ou regra. Antes de registrar_visita, confirme imóvel e período com o cliente.\n\n"
            f"Mensagem do cliente: {mensagem_do_cliente}"
        )

    return mcp


def servidor_padrao() -> MCPServer:
    s = get_settings()
    rag = ServicoRAG(Repositorio(s.database_url), criar_embedder(s.embeddings_provider), top_k=s.rag_top_k)
    return criar_servidor(rag)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--http", action="store_true", help="servir via HTTP em vez de stdio")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()
    if args.http:
        servidor_padrao().run("streamable-http", host="0.0.0.0", port=args.port)
    else:
        servidor_padrao().run()
