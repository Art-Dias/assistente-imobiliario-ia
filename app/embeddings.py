"""Embeddings: transformam texto em um vetor de números que representa o *significado*.

Textos parecidos viram vetores próximos. "apê perto do parque" e "apartamento ao lado
da área verde" quase não têm palavras em comum, mas ficam perto no espaço vetorial.
É isso que permite busca por significado em vez de busca por palavra exata.

O Claude não gera embeddings. Por isso o projeto tem três opções intercambiáveis,
todas com a mesma interface (embed_documentos / embed_consulta):
- LocalEmbedder: modelo multilíngue gratuito que roda na sua máquina (padrão).
- VoyageEmbedder: API da Voyage AI, a opção recomendada pela Anthropic em produção.
- HashEmbedder: sem modelo nem rede. Só captura semelhança de palavras/pedaços de
  palavras. Serve para testes e CI, onde precisamos de algo rápido e determinístico.
"""
import hashlib
import math
import re
import unicodedata
from functools import lru_cache
from typing import Protocol


class Embedder(Protocol):
    nome: str
    dim: int

    def embed_documentos(self, textos: list[str]) -> list[list[float]]: ...
    def embed_consulta(self, texto: str) -> list[float]: ...


def _normalizar(v: list[float]) -> list[float]:
    norma = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norma for x in v]


class HashEmbedder:
    """Embedding de "hashing trick": cada palavra e cada trigrama de letras cai numa posição do vetor.

    Não entende sinônimos, mas é determinístico, instantâneo e não precisa de internet.
    """

    nome = "hash"

    def __init__(self, dim: int = 384):
        self.dim = dim

    def _tokens(self, texto: str) -> list[str]:
        texto = unicodedata.normalize("NFKD", texto.lower())
        texto = "".join(c for c in texto if not unicodedata.combining(c))
        palavras = re.findall(r"[a-z0-9]+", texto)
        tokens = list(palavras)
        for p in palavras:
            p = f"_{p}_"
            tokens += [p[i : i + 3] for i in range(len(p) - 2)]
        return tokens

    def _vetor(self, texto: str) -> list[float]:
        v = [0.0] * self.dim
        for t in self._tokens(texto):
            h = int(hashlib.md5(t.encode()).hexdigest(), 16)
            v[h % self.dim] += 1.0 if (h >> 64) % 2 else -1.0
        return _normalizar(v)

    def embed_documentos(self, textos: list[str]) -> list[list[float]]:
        return [self._vetor(t) for t in textos]

    def embed_consulta(self, texto: str) -> list[float]:
        return self._vetor(texto)


class LocalEmbedder:
    """Modelo multilíngue (entende português) que roda localmente via fastembed/ONNX.

    Na primeira execução baixa o modelo (~220 MB) do Hugging Face.
    """

    nome = "local"
    MODELO = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    dim = 384

    def __init__(self):
        from fastembed import TextEmbedding  # import aqui: só carrega se for usado

        self.modelo = TextEmbedding(self.MODELO)

    def embed_documentos(self, textos: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self.modelo.embed(textos)]

    def embed_consulta(self, texto: str) -> list[float]:
        return self.embed_documentos([texto])[0]


class VoyageEmbedder:
    """API da Voyage AI. Diferencia documento de consulta (input_type), o que melhora a busca."""

    nome = "voyage"
    MODELO = "voyage-3.5"
    dim = 1024

    def __init__(self):
        import voyageai

        self.client = voyageai.Client()  # lê VOYAGE_API_KEY do ambiente

    def _embed(self, textos: list[str], tipo: str) -> list[list[float]]:
        r = self.client.embed(textos, model=self.MODELO, input_type=tipo, output_dimension=self.dim)
        return r.embeddings

    def embed_documentos(self, textos: list[str]) -> list[list[float]]:
        return self._embed(textos, "document")

    def embed_consulta(self, texto: str) -> list[float]:
        return self._embed([texto], "query")[0]


@lru_cache
def criar_embedder(provider: str) -> Embedder:
    if provider == "hash":
        return HashEmbedder()
    if provider == "local":
        return LocalEmbedder()
    if provider == "voyage":
        return VoyageEmbedder()
    raise ValueError(f"EMBEDDINGS_PROVIDER desconhecido: {provider}")
