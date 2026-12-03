"""Camada que conversa com o Claude. Todo o resto do projeto passa por aqui.

Por que isolar? Assim o código da API não sabe nada de SDK, e nos testes
trocamos o Claude de verdade por um falso, sem gastar dinheiro nem precisar de internet.
"""
import logging
import time
from dataclasses import dataclass
from typing import TypeVar

import anthropic
from pydantic import BaseModel

from .schemas import LeadAnalysis

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# Preço em US$ por 1 milhão de tokens (entrada, saída). Confira a tabela oficial ao atualizar.
PRECOS = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}

SYSTEM_ANALISE = """Você analisa mensagens que clientes mandam para uma imobiliária pelo WhatsApp.
Extraia a intenção e os dados do imóvel desejado.
- Use null para o que o cliente não disse. Nunca invente valores.
- Converta valores como "800 mil" para 800000 e "3 mil por mês" para 3000.
- urgencia alta = cliente fala em prazo curto ("essa semana", "urgente", "mudança no mês que vem").
- Se o cliente quer visitar um imóvel específico, a intenção é agendar_visita."""


class LLMError(Exception):
    """Erro que a API transforma em resposta HTTP amigável."""


@dataclass
class Uso:
    modelo: str
    tokens_entrada: int
    tokens_saida: int
    latencia_ms: float
    operacao: str = "analisar_mensagem"

    @property
    def custo_usd(self) -> float:
        p_in, p_out = PRECOS.get(self.modelo, (0.0, 0.0))
        return (self.tokens_entrada * p_in + self.tokens_saida * p_out) / 1_000_000

    def to_dict(self) -> dict:
        return {
            "operacao": self.operacao,
            "modelo": self.modelo,
            "tokens_entrada": self.tokens_entrada,
            "tokens_saida": self.tokens_saida,
            "custo_usd": round(self.custo_usd, 6),
            "latencia_ms": round(self.latencia_ms, 1),
        }


class ClaudeClient:
    def __init__(self, model: str, effort: str = "low", client: anthropic.Anthropic | None = None):
        # Sem argumentos, o SDK lê a credencial do ambiente (ANTHROPIC_API_KEY).
        # max_retries refaz sozinho erros temporários (429, 5xx, rede).
        self.client = client or anthropic.Anthropic(max_retries=3)
        self.model = model
        self.effort = effort

    def _parse(self, operacao: str, system: str, conteudo: str, formato: type[T]) -> tuple[T, Uso]:
        """Uma chamada ao Claude que devolve um objeto Pydantic já validado.

        - output_format: o Claude é obrigado a responder no formato do schema
          (structured outputs). O SDK valida e devolve o objeto pronto.
        - effort: quanto o modelo "pensa". Tarefas simples -> low (mais barato e rápido).
        - fallbacks="default": se o modelo recusar por política de segurança,
          a própria API tenta de novo num modelo alternativo, na mesma chamada.
        """
        inicio = time.perf_counter()
        try:
            resposta = self.client.beta.messages.parse(
                model=self.model,
                max_tokens=4000,
                system=system,
                messages=[{"role": "user", "content": conteudo}],
                output_format=formato,
                output_config={"effort": self.effort},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.RateLimitError as e:
            raise LLMError("Limite de uso da API atingido, tente de novo em instantes") from e
        except anthropic.AuthenticationError as e:
            raise LLMError("Credencial da API do Claude inválida ou ausente") from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"Erro da API do Claude ({e.status_code})") from e
        except anthropic.APIConnectionError as e:
            raise LLMError("Sem conexão com a API do Claude") from e

        uso = Uso(
            modelo=resposta.model,
            tokens_entrada=resposta.usage.input_tokens,
            tokens_saida=resposta.usage.output_tokens,
            latencia_ms=(time.perf_counter() - inicio) * 1000,
            operacao=operacao,
        )
        log.info("claude_call %s", uso.to_dict())

        if resposta.stop_reason == "refusal":
            raise LLMError("O modelo recusou a mensagem")
        if resposta.parsed_output is None:
            raise LLMError(f"Resposta sem saída estruturada (stop_reason={resposta.stop_reason})")
        return resposta.parsed_output, uso

    def analisar_mensagem(self, mensagem: str) -> tuple[LeadAnalysis, Uso]:
        return self._parse("analisar_mensagem", SYSTEM_ANALISE, mensagem, LeadAnalysis)
