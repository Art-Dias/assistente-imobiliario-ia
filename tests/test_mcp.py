"""Etapa 4: o servidor MCP testado com um cliente MCP de verdade, conectado em memória."""
import json

import pytest
from mcp import Client

from app.mcp_server import criar_servidor
from app.rag import ServicoRAG

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def servidor(repo, embedder):
    return criar_servidor(ServicoRAG(repo, embedder))


def conteudo(resultado):
    """Resultado estruturado de uma ferramenta (o JSON que o modelo recebe)."""
    assert not resultado.is_error, resultado.content
    return resultado.structured_content


async def test_lista_ferramentas_recursos_e_prompts(servidor):
    async with Client(servidor) as c:
        nomes = {t.name for t in (await c.list_tools()).tools}
        assert nomes == {"buscar_imoveis", "detalhes_imovel", "consultar_politicas", "registrar_visita"}
        prompts = {p.name for p in (await c.list_prompts()).prompts}
        assert "atendimento_whatsapp" in prompts


async def test_buscar_imoveis_via_mcp(servidor):
    async with Client(servidor) as c:
        r = conteudo(await c.call_tool("buscar_imoveis", {"consulta": "terreno para construir", "finalidade": "venda"}))
        imoveis = r["result"]
        assert imoveis[0]["codigo"] == "IMV-010"
        assert all(i["finalidade"] == "venda" for i in imoveis)


async def test_detalhes_de_codigo_inexistente_vira_erro_de_ferramenta(servidor):
    async with Client(servidor) as c:
        r = await c.call_tool("detalhes_imovel", {"codigo": "IMV-999"})
        assert r.is_error and "não existe" in r.content[0].text


async def test_consultar_politicas_via_mcp(servidor):
    async with Client(servidor) as c:
        r = conteudo(await c.call_tool("consultar_politicas", {"pergunta": "quais documentos preciso para alugar"}))
        assert r["result"][0]["fonte"] == "locacao-documentos-e-garantias.md"


async def test_registrar_visita_via_mcp(servidor):
    async with Client(servidor) as c:
        r = conteudo(await c.call_tool("registrar_visita",
                                       {"telefone": "5519000000099", "codigo": "imv-002", "preferencia": "sábado 10h"}))
        assert r["codigo"] == "IMV-002" and r["status"] == "solicitada"


async def test_ler_documento_como_recurso(servidor):
    async with Client(servidor) as c:
        lista = await c.read_resource("imobiliaria://documentos")
        nomes = json.loads(lista.contents[0].text)
        assert "visitas-e-atendimento.md" in nomes
        doc = await c.read_resource("imobiliaria://documentos/visitas-e-atendimento.md")
        assert "domingos" in doc.contents[0].text


# ---------- agente autônomo (Claude falso decide chamar uma ferramenta) ----------

from types import SimpleNamespace  # noqa: E402

from app.agente_mcp import perguntar  # noqa: E402


class SDKComFerramentas:
    """1ª chamada: pede buscar_imoveis. 2ª chamada: responde com texto."""

    def __init__(self):
        self.requisicoes = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.requisicoes.append(kwargs)
        if len(self.requisicoes) == 1:
            uso = SimpleNamespace(type="tool_use", id="toolu_1", name="buscar_imoveis",
                                  input={"consulta": "casa com quintal para cachorro", "finalidade": "aluguel",
                                         "cidade": "Campinas"})
            return SimpleNamespace(stop_reason="tool_use", content=[uso])
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text="Achei a IMV-008!")])


async def test_agente_autonomo_executa_ferramenta_e_devolve_resultado(servidor):
    sdk = SDKComFerramentas()
    r = await perguntar(servidor, "quero alugar casa com quintal em Campinas", claude=sdk, model="claude-opus-5-5")
    assert r["resposta"] == "Achei a IMV-008!"
    assert r["ferramentas_chamadas"][0]["ferramenta"] == "buscar_imoveis"
    # as ferramentas do MCP foram oferecidas ao Claude
    assert {t["name"] for t in sdk.requisicoes[0]["tools"]} >= {"buscar_imoveis", "registrar_visita"}
    # o resultado da ferramenta voltou para o Claude, ligado ao tool_use certo
    resultado = sdk.requisicoes[1]["messages"][2]["content"][0]  # [user, assistant(tool_use), user(tool_result)]
    assert resultado["tool_use_id"] == "toolu_1" and "IMV-008" in resultado["content"]
