"""Etapa 5: registro de cada chamada ao Claude e o painel /metricas."""
from types import SimpleNamespace

import anthropic
import httpx
import pytest
from fastapi.testclient import TestClient

from app.llm import ClaudeClient, LLMError, Uso
from app.main import app, get_repo


def test_chamada_com_sucesso_e_registrada():
    registrados = []
    sdk = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=lambda **k: SimpleNamespace(
        model="claude-opus-5-5", stop_reason="end_turn", parsed_output=object(),
        usage=SimpleNamespace(input_tokens=100, output_tokens=10)))))
    ClaudeClient("claude-opus-5-5", client=sdk, registrar=registrados.append).analisar_mensagem("oi tudo bem")
    assert registrados[0].operacao == "analisar_mensagem" and registrados[0].erro is None


def test_erro_da_api_tambem_e_registrado():
    registrados = []
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")

    def parse(**k):
        raise anthropic.RateLimitError("429", response=httpx.Response(429, request=req), body=None)

    sdk = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=parse)))
    with pytest.raises(LLMError, match="Limite"):
        ClaudeClient("claude-opus-5-5", client=sdk, registrar=registrados.append).analisar_mensagem("oi tudo bem")
    assert registrados[0].erro.startswith("Limite")


def test_falha_ao_registrar_nao_derruba_o_atendimento():
    def quebra(uso):
        raise RuntimeError("banco fora do ar")

    sdk = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=lambda **k: SimpleNamespace(
        model="claude-opus-5-5", stop_reason="end_turn", parsed_output="ok",
        usage=SimpleNamespace(input_tokens=1, output_tokens=1)))))
    assert ClaudeClient("claude-opus-5-5", client=sdk, registrar=quebra).analisar_mensagem("oi")[0] == "ok"


def test_painel_de_metricas(repo):
    with repo.conexao() as conn:
        conn.execute("TRUNCATE llm_chamadas")
    for lat in (800, 1000, 3000):
        repo.registrar_chamada(Uso("claude-opus-5-5", 1000, 100, lat, "redigir_resposta"))
    repo.registrar_chamada(Uso("claude-opus-5-5", 0, 0, 50, "analisar_mensagem", erro="Sem conexão"))

    app.dependency_overrides[get_repo] = lambda: repo
    r = TestClient(app).get("/metricas")
    app.dependency_overrides.clear()

    assert r.status_code == 200 and r.headers["x-request-id"]
    m = r.json()
    assert m["chamadas"] == 4
    assert m["custo_total_usd"] == pytest.approx(3 * (1000 * 4 + 100 * 20) / 1e6)
    redigir = next(o for o in m["por_operacao"] if o["operacao"] == "redigir_resposta")
    assert redigir["latencia_p50_ms"] == 1000 and redigir["taxa_erro"] == 0
    analisar = next(o for o in m["por_operacao"] if o["operacao"] == "analisar_mensagem")
    assert analisar["taxa_erro"] == 1
