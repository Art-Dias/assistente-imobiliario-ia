"""Carga do banco: lê os dados fictícios, gera embeddings e grava no Postgres.

Rode com:  python -m app.ingest

É a parte "offline" do RAG. Roda uma vez (ou quando os documentos mudam),
não a cada pergunta.
"""
import json
import logging
import re
from pathlib import Path

from .config import get_settings
from .db import Repositorio
from .embeddings import Embedder, criar_embedder

log = logging.getLogger(__name__)

DADOS = Path(__file__).resolve().parent.parent / "data"


def texto_do_imovel(imovel: dict) -> str:
    """O texto que vira vetor. Junta o que descreve o imóvel em linguagem natural."""
    return (
        f"{imovel['titulo']}. {imovel['tipo'].capitalize()} para {imovel['finalidade']} "
        f"em {imovel['bairro']}, {imovel['cidade']}. {imovel['descricao']}"
    )


def dividir_em_trechos(nome_arquivo: str, markdown: str) -> list[dict]:
    """Chunking por seção: cada '## Título' vira um trecho.

    Cada trecho carrega o título do documento e da seção. Assim um trecho como
    "Antecedência e documentos" não fica ambíguo: o vetor sabe que é sobre *visitas*.
    """
    titulo_doc = re.search(r"^# (.+)$", markdown, re.M)
    titulo_doc = titulo_doc.group(1).strip() if titulo_doc else nome_arquivo
    trechos = []
    for bloco in re.split(r"^## ", markdown, flags=re.M)[1:]:
        secao, _, corpo = bloco.partition("\n")
        corpo = corpo.strip()
        if corpo:
            trechos.append({
                "fonte": nome_arquivo,
                "secao": secao.strip(),
                "conteudo": f"{titulo_doc} > {secao.strip()}\n{corpo}",
            })
    return trechos


def carregar(repo: Repositorio, embedder: Embedder) -> dict:
    imoveis = json.loads((DADOS / "imoveis.json").read_text(encoding="utf-8"))
    trechos = []
    for arquivo in sorted((DADOS / "documentos").glob("*.md")):
        trechos += dividir_em_trechos(arquivo.name, arquivo.read_text(encoding="utf-8"))

    repo.recriar_schema(embedder.dim)
    repo.inserir_imoveis(imoveis, embedder.embed_documentos([texto_do_imovel(i) for i in imoveis]))
    repo.inserir_trechos(trechos, embedder.embed_documentos([t["conteudo"] for t in trechos]))
    return {"imoveis": len(imoveis), "trechos": len(trechos), "embedder": embedder.nome, "dim": embedder.dim}


def banco_ja_carregado(repo: Repositorio) -> bool:
    with repo.conexao() as conn:
        existe = conn.execute("SELECT to_regclass('imoveis') IS NOT NULL AS ok").fetchone()["ok"]
        return existe and conn.execute("SELECT count(*) AS n FROM imoveis").fetchone()["n"] > 0


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--se-vazio", action="store_true",
                        help="só carrega se o banco estiver vazio (usado ao subir o container)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    s = get_settings()
    repo = Repositorio(s.database_url)
    if args.se_vazio and banco_ja_carregado(repo):
        print("Banco já carregado, nada a fazer.")
    else:
        print(f"Carga concluída: {carregar(repo, criar_embedder(s.embeddings_provider))}")
