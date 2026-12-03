"""Configuração lida de variáveis de ambiente (ou do arquivo .env)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    model: str = "claude-opus-5-5"
    # Quanto o modelo "pensa" antes de responder: low | medium | high.
    # Extrair dados de uma mensagem curta é tarefa simples, então low basta.
    effort: str = "low"


@lru_cache
def get_settings() -> Settings:
    return Settings()
