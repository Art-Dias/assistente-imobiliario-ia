"""Formatos de entrada e saída. O LeadAnalysis é o "contrato" que o Claude é obrigado a seguir."""
from enum import Enum

from pydantic import BaseModel, Field


class Intencao(str, Enum):
    comprar = "comprar"
    alugar = "alugar"
    agendar_visita = "agendar_visita"
    duvida_contrato = "duvida_contrato"
    outro = "outro"


class Urgencia(str, Enum):
    baixa = "baixa"
    media = "media"
    alta = "alta"


class LeadAnalysis(BaseModel):
    """O que a imobiliária quer saber de cada mensagem que chega no WhatsApp."""

    intencao: Intencao
    tipo_imovel: str | None = Field(None, description="casa, apartamento, terreno, sala comercial...")
    cidade: str | None
    bairro: str | None
    quartos_min: int | None
    orcamento_max_reais: float | None
    urgencia: Urgencia
    resumo: str = Field(description="Uma frase resumindo o pedido do cliente")


class MensagemIn(BaseModel):
    mensagem: str = Field(min_length=3, max_length=4000)


class AnaliseOut(BaseModel):
    analise: LeadAnalysis
    uso: dict
