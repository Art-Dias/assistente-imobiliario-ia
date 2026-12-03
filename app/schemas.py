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


# ---------- Etapa 2: RAG ----------

class Finalidade(str, Enum):
    venda = "venda"
    aluguel = "aluguel"


class FiltrosImovel(BaseModel):
    """Filtros exatos aplicados no SQL antes da busca por significado."""

    finalidade: Finalidade | None = None
    tipo: str | None = None
    cidade: str | None = None
    quartos_min: int | None = Field(None, ge=0)
    preco_max: float | None = Field(None, gt=0)
    aceita_pet: bool | None = None


class BuscaImoveisIn(BaseModel):
    consulta: str = Field(min_length=3, max_length=500, examples=["casa com quintal para cachorro"])
    filtros: FiltrosImovel = FiltrosImovel()
    limite: int = Field(5, ge=1, le=20)


class Imovel(BaseModel):
    codigo: str
    titulo: str
    tipo: str
    finalidade: Finalidade
    cidade: str
    bairro: str
    quartos: int
    vagas: int
    area_m2: float
    preco: float
    condominio: float
    aceita_pet: bool
    descricao: str
    similaridade: float | None = Field(None, description="1 = idêntico em significado, 0 = sem relação")


class Trecho(BaseModel):
    """Um pedaço de documento recuperado do banco vetorial."""

    fonte: str
    secao: str
    conteudo: str
    similaridade: float


class RespostaRAG(BaseModel):
    """Formato que o Claude é obrigado a seguir ao responder com base nos documentos."""

    encontrou_resposta: bool = Field(description="false se os trechos não trazem a resposta")
    resposta: str = Field(description="Resposta curta e cordial, em português, para mandar no WhatsApp")
    fontes: list[str] = Field(description="Nomes dos arquivos dos trechos usados na resposta")


class PerguntaIn(BaseModel):
    pergunta: str = Field(min_length=3, max_length=1000, examples=["Quais documentos preciso para alugar?"])


class PerguntaOut(BaseModel):
    resposta: RespostaRAG
    trechos: list[Trecho]
    uso: dict | None


# ---------- Etapa 3: agente ----------

class RespostaCliente(BaseModel):
    mensagem: str = Field(description="Texto que será enviado ao cliente no WhatsApp")
    precisa_humano: bool = Field(description="true se um corretor deve assumir a conversa")


class AgenteIn(BaseModel):
    telefone: str = Field(min_length=8, max_length=20, examples=["5519999990001"],
                          description="Identifica a conversa: o agente lembra do histórico deste número")
    mensagem: str = Field(min_length=1, max_length=4000)


class AgenteOut(BaseModel):
    resposta: str
    rota: str
    precisa_humano: bool
    imoveis: list[Imovel] = []
    fontes: list[str] = []
    visita: dict | None = None
    custo_usd: float
