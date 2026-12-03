"""Etapa 5: as métricas dos evals e um "portão de qualidade" da busca."""
from app.rag import ServicoRAG
from evals.rodar import comparar_extracao, metricas_recuperacao, posicao, suite_recuperacao


def test_posicao():
    assert posicao(["a", "b", "c"], ["b"]) == 2
    assert posicao(["a", "b"], ["x"]) is None
    assert posicao(["a", "b"], ["x", "a"]) == 1


def test_metricas_recuperacao():
    m = metricas_recuperacao([1, 2, None, 1])
    assert m["hit@1"] == 0.5 and m["hit@3"] == 0.75
    assert m["mrr"] == round((1 + 0.5 + 0 + 1) / 4, 3)


def test_comparar_extracao_ignora_acento_e_caixa():
    cmp = comparar_extracao(
        {"cidade": "Cambuí", "quartos_min": 2, "orcamento_max_reais": 800000, "bairro": None},
        {"cidade": "cambui", "quartos_min": 2, "orcamento_max_reais": 800000.0, "bairro": "Centro"},
    )
    assert cmp == {"cidade": True, "quartos_min": True, "orcamento_max_reais": True, "bairro": False}


def test_busca_nao_piorou(repo, embedder):
    """Portão de qualidade: se alguém mexer no chunking ou na busca e a qualidade cair, o teste falha.
    Com o HashEmbedder o mínimo é mais baixo; com embeddings semânticos espera-se mais."""
    r = suite_recuperacao(ServicoRAG(repo, embedder))
    assert r["documentos"]["hit@3"] >= 0.85
    assert r["imoveis"]["hit@3"] >= 0.80
