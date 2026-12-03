"""Testes sem gastar API: o Claude é trocado por um falso via dependency_overrides."""
from fastapi.testclient import TestClient

from app.llm import LLMError, Uso
from app.main import app, get_claude
from app.schemas import Intencao, LeadAnalysis, Urgencia


class ClaudeFalso:
    def analisar_mensagem(self, mensagem):
        analise = LeadAnalysis(
            intencao=Intencao.comprar, tipo_imovel="apartamento", cidade="Indaiatuba",
            bairro=None, quartos_min=3, orcamento_max_reais=800000.0,
            urgencia=Urgencia.media, resumo="Quer comprar apê de 3 quartos até 800 mil",
        )
        return analise, Uso("claude-opus-5-5", 300, 100, 850.0)


class ClaudeQuebrado:
    def analisar_mensagem(self, mensagem):
        raise LLMError("Sem conexão com a API do Claude")


def cliente(fake):
    app.dependency_overrides[get_claude] = lambda: fake
    return TestClient(app)


def test_health():
    assert cliente(ClaudeFalso()).get("/health").json() == {"status": "ok"}


def test_analisar_devolve_dados_estruturados():
    r = cliente(ClaudeFalso()).post(
        "/mensagens/analisar",
        json={"mensagem": "Oi, procuro apê de 3 quartos em Indaiatuba até 800 mil"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["analise"]["intencao"] == "comprar"
    assert body["analise"]["quartos_min"] == 3
    # custo = (300*4 + 100*20) / 1M
    assert body["uso"]["custo_usd"] == 0.0032


def test_mensagem_curta_demais_da_422():
    assert cliente(ClaudeFalso()).post("/mensagens/analisar", json={"mensagem": "oi"}).status_code == 422


def test_falha_do_claude_vira_502():
    r = cliente(ClaudeQuebrado()).post("/mensagens/analisar", json={"mensagem": "quero alugar uma casa"})
    assert r.status_code == 502
