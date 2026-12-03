"""API. Rode com:  uvicorn app.main:app --reload   e abra http://localhost:8000/docs"""
import logging
from functools import lru_cache

from fastapi import Depends, FastAPI, HTTPException

from .agente import conversar, criar_agente
from .config import get_settings
from .db import Repositorio
from .embeddings import criar_embedder
from .llm import ClaudeClient, LLMError
from .rag import ServicoRAG
from .schemas import AgenteIn, AgenteOut, AnaliseOut, BuscaImoveisIn, Imovel, MensagemIn, PerguntaIn, PerguntaOut

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(
    title="Assistente de IA para Imobiliária",
    version="0.3.0",
    description="Projeto de portfólio com dados fictícios: Claude, RAG com pgvector, agente LangGraph e MCP.",
)


# ---------- dependências (nos testes, cada uma é trocada por uma versão falsa) ----------

def get_claude() -> ClaudeClient:
    s = get_settings()
    return ClaudeClient(model=s.model, effort=s.effort)


def get_rag(claude: ClaudeClient = Depends(get_claude)) -> ServicoRAG:
    s = get_settings()
    return ServicoRAG(
        repo=Repositorio(s.database_url),
        embedder=criar_embedder(s.embeddings_provider),
        claude=claude,
        top_k=s.rag_top_k,
    )


@lru_cache
def get_agente():
    # Um agente só para a aplicação inteira: é ele que guarda a memória das conversas.
    claude = get_claude()
    rag = get_rag(claude)
    return criar_agente(claude, rag, rag.repo)


# ---------- rotas ----------

@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/mensagens/analisar", response_model=AnaliseOut, tags=["Etapa 1"])
def analisar(body: MensagemIn, claude: ClaudeClient = Depends(get_claude)):
    try:
        analise, uso = claude.analisar_mensagem(body.mensagem)
    except LLMError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return AnaliseOut(analise=analise, uso=uso.to_dict())


@app.post("/imoveis/buscar", response_model=list[Imovel], tags=["Etapa 2"])
def buscar_imoveis(body: BuscaImoveisIn, rag: ServicoRAG = Depends(get_rag)):
    """Busca semântica + filtros. Não chama o Claude: só embeddings e SQL."""
    return rag.buscar_imoveis(body.consulta, body.filtros, body.limite)


@app.get("/imoveis/{codigo}", response_model=Imovel, tags=["Etapa 2"])
def obter_imovel(codigo: str, rag: ServicoRAG = Depends(get_rag)):
    imovel = rag.repo.obter_imovel(codigo)
    if not imovel:
        raise HTTPException(status_code=404, detail=f"Imóvel {codigo} não encontrado")
    return imovel


@app.post("/perguntas", response_model=PerguntaOut, tags=["Etapa 2"])
def perguntar(body: PerguntaIn, rag: ServicoRAG = Depends(get_rag)):
    """Responde dúvidas sobre políticas da imobiliária com RAG (busca + Claude)."""
    try:
        resposta, trechos, uso = rag.responder(body.pergunta)
    except LLMError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return PerguntaOut(resposta=resposta, trechos=trechos, uso=uso.to_dict() if uso else None)


@app.post("/agente/mensagem", response_model=AgenteOut, tags=["Etapa 3"])
def mensagem_para_agente(body: AgenteIn, agente=Depends(get_agente)):
    """Simula uma mensagem de WhatsApp chegando. O agente lembra da conversa por telefone."""
    try:
        return AgenteOut(**conversar(agente, body.telefone, body.mensagem))
    except LLMError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
