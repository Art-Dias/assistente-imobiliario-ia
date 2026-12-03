"""RAG (Retrieval-Augmented Generation): busca primeiro, gera depois.

Fluxo de uma pergunta:
1. Retrieval: a pergunta vira vetor e buscamos no pgvector os trechos mais parecidos.
2. Augmentation: colocamos esses trechos no prompt.
3. Generation: o Claude responde usando SÓ esses trechos e diz quais usou.

Por que não colocar todos os documentos no prompt? Com 5 arquivos até daria. Com
5 mil contratos e políticas, não: fica caro, lento e o modelo se perde. O RAG manda
só o que importa para aquela pergunta.
"""
from dataclasses import dataclass

from .db import Repositorio
from .embeddings import Embedder
from .llm import ClaudeClient, Uso
from .schemas import FiltrosImovel, Imovel, RespostaRAG, Trecho

# Abaixo disso o trecho provavelmente não tem relação com a pergunta.
SIMILARIDADE_MINIMA = 0.15


@dataclass
class ServicoRAG:
    repo: Repositorio
    embedder: Embedder
    claude: ClaudeClient | None = None
    top_k: int = 4

    def buscar_imoveis(self, consulta: str, filtros: FiltrosImovel | None = None, limite: int = 5) -> list[Imovel]:
        return self.repo.buscar_imoveis(self.embedder.embed_consulta(consulta), filtros or FiltrosImovel(), limite)

    def buscar_trechos(self, pergunta: str) -> list[Trecho]:
        trechos = self.repo.buscar_trechos(self.embedder.embed_consulta(pergunta), self.top_k)
        return [t for t in trechos if t.similaridade >= SIMILARIDADE_MINIMA]

    def responder(self, pergunta: str) -> tuple[RespostaRAG, list[Trecho], Uso | None]:
        trechos = self.buscar_trechos(pergunta)
        if not trechos:
            # Nada relevante: nem chamamos o Claude. Economiza e evita alucinação.
            return RespostaRAG(
                encontrou_resposta=False,
                resposta="Não encontrei essa informação nas nossas políticas. Vou passar para um corretor te responder.",
                fontes=[],
            ), [], None
        if self.claude is None:
            raise RuntimeError("ServicoRAG sem ClaudeClient não pode gerar respostas")
        resposta, uso = self.claude.responder_com_trechos(pergunta, trechos)
        # Só aceitamos fontes que de fato foram enviadas (defesa contra fonte inventada).
        enviadas = {t.fonte for t in trechos}
        resposta.fontes = [f for f in resposta.fontes if f in enviadas]
        return resposta, trechos, uso
