"""Camada que conversa com o Claude. Todo o resto do projeto passa por aqui.

Por que isolar? Assim o código da API não sabe nada de SDK, e nos testes
trocamos o Claude de verdade por um falso, sem gastar dinheiro nem precisar de internet.
"""
import logging
import time
from dataclasses import dataclass
from typing import Callable, TypeVar

import anthropic
from pydantic import BaseModel

from .schemas import LeadAnalysis, RespostaCliente, RespostaRAG, Trecho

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


SYSTEM_RAG = """Você é o assistente de atendimento da Imobiliária Horizonte (empresa fictícia).
Responda a pergunta do cliente usando APENAS os trechos de documentos fornecidos.
- Se os trechos não trazem a resposta, marque encontrou_resposta=false e diga que vai encaminhar a um corretor.
- Não use conhecimento externo sobre leis ou valores. Se não está nos trechos, você não sabe.
- Responda em português, em tom cordial e curto (é uma mensagem de WhatsApp).
- Em fontes, liste os nomes dos arquivos dos trechos que você usou."""


SYSTEM_REDIGIR = """Você é o assistente de WhatsApp da Imobiliária Horizonte (empresa fictícia).
Escreva a próxima mensagem para o cliente com base no contexto que o sistema levantou.
- Use só os imóveis e dados do contexto. Nunca invente imóvel, preço, endereço ou horário.
- Ao sugerir imóveis, cite o código (ex.: IMV-001), o preço e um diferencial de cada um.
- Se não houver imóveis que atendam, diga isso e peça para o cliente flexibilizar algum critério.
- Se faltar informação importante (cidade, compra ou aluguel, orçamento), faça UMA pergunta.
- Tom cordial, frases curtas, no máximo 6 linhas. Sem markdown pesado.
- precisa_humano=true se o cliente pedir para falar com uma pessoa, reclamar ou negociar valores."""


def formatar_trechos(trechos: list[Trecho]) -> str:
    return "\n\n".join(
        f'<trecho fonte="{t.fonte}" secao="{t.secao}">\n{t.conteudo}\n</trecho>' for t in trechos
    )


class LLMError(Exception):
    """Erro que a API transforma em resposta HTTP amigável."""


def traduzir_erro(e: anthropic.APIError) -> str:
    # Do mais específico para o mais genérico.
    if isinstance(e, anthropic.RateLimitError):
        return "Limite de uso da API atingido, tente de novo em instantes"
    if isinstance(e, anthropic.AuthenticationError):
        return "Credencial da API do Claude inválida ou ausente"
    if isinstance(e, anthropic.APIStatusError):
        return f"Erro da API do Claude ({e.status_code})"
    if isinstance(e, anthropic.APIConnectionError):
        return "Sem conexão com a API do Claude"
    return "Erro inesperado na API do Claude"


@dataclass
class Uso:
    modelo: str
    tokens_entrada: int
    tokens_saida: int
    latencia_ms: float
    operacao: str = "analisar_mensagem"
    erro: str | None = None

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
            "erro": self.erro,
        }


class ClaudeClient:
    def __init__(self, model: str, effort: str = "low", client: anthropic.Anthropic | None = None,
                 registrar: Callable[[Uso], None] | None = None):
        # Sem argumentos, o SDK lê a credencial do ambiente (ANTHROPIC_API_KEY).
        # max_retries refaz sozinho erros temporários (429, 5xx, rede).
        self.client = client or anthropic.Anthropic(max_retries=3)
        self.model = model
        self.effort = effort
        # Etapa 5: função chamada a cada requisição (ex.: grava no banco para o painel de métricas).
        self.registrar = registrar

    def _registrar(self, uso: Uso) -> None:
        log.info("claude_call %s", uso.to_dict())
        if self.registrar:
            try:
                self.registrar(uso)
            except Exception:  # monitoramento nunca pode derrubar o atendimento
                log.exception("falha ao registrar uso")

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
        except anthropic.APIError as e:
            erro = traduzir_erro(e)
            self._registrar(Uso(self.model, 0, 0, (time.perf_counter() - inicio) * 1000, operacao, erro=erro))
            raise LLMError(erro) from e
        except TypeError as e:
            # O SDK levanta TypeError quando não há credencial nenhuma configurada.
            if "authentication" not in str(e):
                raise
            raise LLMError("Credencial da API do Claude não configurada (defina ANTHROPIC_API_KEY)") from e

        uso = Uso(
            modelo=resposta.model,
            tokens_entrada=resposta.usage.input_tokens,
            tokens_saida=resposta.usage.output_tokens,
            latencia_ms=(time.perf_counter() - inicio) * 1000,
            operacao=operacao,
        )
        if resposta.stop_reason == "refusal":
            uso.erro = "O modelo recusou a mensagem"
        elif resposta.parsed_output is None:
            uso.erro = f"Resposta sem saída estruturada (stop_reason={resposta.stop_reason})"
        self._registrar(uso)
        if uso.erro:
            raise LLMError(uso.erro)
        return resposta.parsed_output, uso

    def analisar_mensagem(self, mensagem: str, contexto: str | None = None) -> tuple[LeadAnalysis, Uso]:
        # contexto (Etapa 3): o que já sabemos do cliente em mensagens anteriores.
        # Assim "e com 3 quartos?" é entendido como continuação da busca anterior.
        conteudo = mensagem if not contexto else (
            f"<o_que_ja_sabemos_do_cliente>\n{contexto}\n</o_que_ja_sabemos_do_cliente>\n\nNova mensagem: {mensagem}"
        )
        return self._parse("analisar_mensagem", SYSTEM_ANALISE, conteudo, LeadAnalysis)

    def responder_com_trechos(self, pergunta: str, trechos: list[Trecho]) -> tuple[RespostaRAG, Uso]:
        # Os trechos vão no conteúdo do usuário, marcados com tags. Assim o modelo
        # distingue claramente o que é documento e o que é a pergunta.
        conteudo = f"<documentos>\n{formatar_trechos(trechos)}\n</documentos>\n\nPergunta do cliente: {pergunta}"
        return self._parse("responder_rag", SYSTEM_RAG, conteudo, RespostaRAG)

    def redigir_resposta(self, contexto: str) -> tuple[RespostaCliente, Uso]:
        return self._parse("redigir_resposta", SYSTEM_REDIGIR, contexto, RespostaCliente)
