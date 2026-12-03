"""Etapa 2: chunking, embeddings, busca híbrida no pgvector e a montagem da resposta RAG."""
from fastapi.testclient import TestClient

from app.ingest import dividir_em_trechos, texto_do_imovel
from app.llm import Uso
from app.main import app, get_rag
from app.rag import ServicoRAG
from app.schemas import Finalidade, FiltrosImovel, RespostaRAG


def cos(a, b):
    return sum(x * y for x, y in zip(a, b))


# ---------- sem banco ----------

def test_chunking_por_secao_carrega_titulo_do_documento():
    md = "# Visitas\n\n## Horários\nSeg a sex.\n\n## Cancelamento\nAvise antes.\n"
    trechos = dividir_em_trechos("visitas.md", md)
    assert [t["secao"] for t in trechos] == ["Horários", "Cancelamento"]
    assert trechos[1]["conteudo"].startswith("Visitas > Cancelamento")


def test_hash_embedder_aproxima_textos_parecidos(embedder):
    q = embedder.embed_consulta("casa com quintal para cachorro")
    perto = embedder.embed_consulta("casa com quintal grande, ótima para quem tem cachorro")
    longe = embedder.embed_consulta("sala comercial com ar-condicionado")
    assert cos(q, perto) > cos(q, longe)
    assert abs(cos(q, q) - 1) < 1e-9  # vetor normalizado


def test_texto_do_imovel_tem_campos_principais():
    t = texto_do_imovel({"titulo": "Casa X", "tipo": "casa", "finalidade": "aluguel",
                         "bairro": "Centro", "cidade": "Itu", "descricao": "Boa."})
    assert "aluguel" in t and "Itu" in t and "Casa X" in t


# ---------- com banco (pgvector) ----------

def test_filtros_sao_respeitados(repo, embedder):
    rag = ServicoRAG(repo, embedder)
    f = FiltrosImovel(finalidade=Finalidade.aluguel, cidade="campinas", aceita_pet=True, preco_max=4500)
    achados = rag.buscar_imoveis("qualquer coisa", f, limite=20)
    assert achados
    for i in achados:
        assert i.finalidade == "aluguel" and i.cidade == "Campinas" and i.aceita_pet and i.preco <= 4500


def test_busca_semantica_ordena_por_relevancia(repo, embedder):
    rag = ServicoRAG(repo, embedder)
    achados = rag.buscar_imoveis("casa com quintal para cachorro", FiltrosImovel(finalidade="aluguel"))
    assert achados[0].codigo == "IMV-008"
    sims = [i.similaridade for i in achados]
    assert sims == sorted(sims, reverse=True)


def test_obter_imovel_por_codigo(repo):
    assert repo.obter_imovel("imv-010").tipo == "terreno"
    assert repo.obter_imovel("IMV-999") is None


def test_recupera_trecho_certo(repo, embedder):
    trechos = ServicoRAG(repo, embedder).buscar_trechos("quais documentos preciso para alugar")
    assert trechos[0].fonte == "locacao-documentos-e-garantias.md"


class ClaudeRAGFalso:
    def __init__(self):
        self.trechos_recebidos = None

    def responder_com_trechos(self, pergunta, trechos):
        self.trechos_recebidos = trechos
        # devolve uma fonte real e uma inventada: a inventada tem que ser descartada
        return RespostaRAG(encontrou_resposta=True, resposta="RG, CPF e comprovante de renda.",
                           fontes=[trechos[0].fonte, "arquivo-inventado.md"]), Uso("claude-opus-5-5", 900, 80, 1200.0)


def test_responder_descarta_fonte_inventada(repo, embedder):
    claude = ClaudeRAGFalso()
    resposta, trechos, uso = ServicoRAG(repo, embedder, claude).responder("documentos para alugar")
    assert claude.trechos_recebidos  # o Claude recebeu contexto
    assert resposta.fontes == ["locacao-documentos-e-garantias.md"]


def test_sem_trecho_relevante_nao_chama_claude(repo, embedder, monkeypatch):
    monkeypatch.setattr("app.rag.SIMILARIDADE_MINIMA", 1.01)  # nada passa no corte
    resposta, trechos, uso = ServicoRAG(repo, embedder, claude=None).responder("qual a capital da França?")
    assert resposta.encontrou_resposta is False and uso is None


def test_rotas_da_etapa_2(repo, embedder):
    app.dependency_overrides[get_rag] = lambda: ServicoRAG(repo, embedder, ClaudeRAGFalso())
    c = TestClient(app)
    r = c.post("/imoveis/buscar", json={"consulta": "terreno para construir", "filtros": {"finalidade": "venda"}})
    assert r.status_code == 200 and r.json()[0]["codigo"] == "IMV-010"
    assert c.get("/imoveis/IMV-404").status_code == 404
    r = c.post("/perguntas", json={"pergunta": "Quais documentos preciso para alugar?"})
    assert r.status_code == 200
    assert r.json()["resposta"]["fontes"] == ["locacao-documentos-e-garantias.md"]
    app.dependency_overrides.clear()
