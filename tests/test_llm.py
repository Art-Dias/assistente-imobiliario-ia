"""Testa a camada do Claude com um SDK falso: confere o que enviamos e como tratamos a resposta."""
from types import SimpleNamespace

import pytest

from app.llm import ClaudeClient, LLMError, Uso
from app.schemas import LeadAnalysis

ANALISE = LeadAnalysis(
    intencao="alugar", tipo_imovel="casa", cidade="Campinas", bairro=None,
    quartos_min=2, orcamento_max_reais=3000, urgencia="alta", resumo="Quer alugar casa",
)


class SDKFalso:
    """Imita client.beta.messages.parse e guarda os argumentos recebidos."""

    def __init__(self, stop_reason="end_turn", parsed=ANALISE):
        self.chamadas = []
        self.stop_reason = stop_reason
        self.parsed = parsed
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, **kwargs):
        self.chamadas.append(kwargs)
        return SimpleNamespace(
            model="claude-opus-5-5",
            stop_reason=self.stop_reason,
            parsed_output=self.parsed,
            usage=SimpleNamespace(input_tokens=1000, output_tokens=200),
        )


def test_envia_schema_effort_e_fallback():
    sdk = SDKFalso()
    analise, uso = ClaudeClient("claude-opus-5-5", "low", client=sdk).analisar_mensagem("casa pra alugar")
    args = sdk.chamadas[0]
    assert args["output_format"] is LeadAnalysis
    assert args["output_config"] == {"effort": "low"}
    assert args["fallbacks"] == "default"
    assert analise.intencao == "alugar"
    assert uso.custo_usd == pytest.approx((1000 * 4 + 200 * 20) / 1_000_000)


def test_recusa_vira_llm_error():
    with pytest.raises(LLMError, match="recusou"):
        ClaudeClient("claude-opus-5-5", client=SDKFalso(stop_reason="refusal")).analisar_mensagem("x x x")


def test_sem_saida_estruturada_vira_llm_error():
    with pytest.raises(LLMError, match="max_tokens"):
        ClaudeClient("claude-opus-5-5", client=SDKFalso(stop_reason="max_tokens", parsed=None)).analisar_mensagem("x")


def test_modelo_desconhecido_custa_zero():
    assert Uso("modelo-x", 100, 100, 1.0).custo_usd == 0
