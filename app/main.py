"""API. Rode com:  uvicorn app.main:app --reload   e abra http://localhost:8000/docs"""
import logging

from fastapi import Depends, FastAPI, HTTPException

from .config import get_settings
from .llm import ClaudeClient, LLMError
from .schemas import AnaliseOut, MensagemIn

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(
    title="Assistente de IA para Imobiliária",
    version="0.1.0",
    description="Etapa 1: análise estruturada de mensagens de clientes com Claude.",
)


def get_claude() -> ClaudeClient:
    # Dependência do FastAPI: nos testes ela é substituída por um cliente falso.
    s = get_settings()
    return ClaudeClient(model=s.model, effort=s.effort)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/mensagens/analisar", response_model=AnaliseOut)
def analisar(body: MensagemIn, claude: ClaudeClient = Depends(get_claude)):
    try:
        analise, uso = claude.analisar_mensagem(body.mensagem)
    except LLMError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return AnaliseOut(analise=analise, uso=uso.to_dict())
