"""Configuração lida de variáveis de ambiente (ou do arquivo .env)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    model: str = "claude-opus-5-5"
    # Quanto o modelo "pensa" antes de responder: low | medium | high.
    # Extrair dados de uma mensagem curta é tarefa simples, então low basta.
    effort: str = "low"

    # Etapa 2: banco vetorial e embeddings
    database_url: str = "postgresql://imob:imob@localhost:5432/imob"
    # local = modelo multilíngue gratuito rodando na sua máquina (fastembed)
    # voyage = API da Voyage AI (recomendada pela Anthropic), precisa de VOYAGE_API_KEY
    # hash = embeddings "de mentira", sem rede; usado nos testes e no CI
    embeddings_provider: str = "local"
    rag_top_k: int = 4


@lru_cache
def get_settings() -> Settings:
    return Settings()
