"""Fixtures compartilhadas.

Os testes que precisam de banco usam um Postgres com pgvector de verdade
(o mesmo do docker-compose). Se o banco não estiver no ar, esses testes são pulados.
Os embeddings usam o HashEmbedder: rápido, determinístico e sem internet.
"""
import os

import psycopg
import pytest

os.environ.setdefault("EMBEDDINGS_PROVIDER", "hash")

from app.db import Repositorio  # noqa: E402
from app.embeddings import HashEmbedder  # noqa: E402
from app.ingest import carregar  # noqa: E402

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://imob:imob@localhost:5432/imob")


@pytest.fixture(scope="session")
def embedder():
    return HashEmbedder()


@pytest.fixture(scope="session")
def repo(embedder):
    try:
        psycopg.connect(TEST_DATABASE_URL, connect_timeout=2).close()
    except psycopg.OperationalError:
        pytest.skip("Postgres com pgvector não está rodando (suba com: docker compose up -d db)")
    r = Repositorio(TEST_DATABASE_URL)
    carregar(r, embedder)
    return r
