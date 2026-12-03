"""Etapa 5: evals. Medem a QUALIDADE do sistema, não só se o código roda.

Três suítes:
- recuperacao: a busca vetorial traz o documento/imóvel certo? (sem Claude, custo zero)
- extracao:    o Claude extrai intenção, cidade, orçamento... corretamente? (usa Claude)
- respostas:   as respostas do RAG são corretas e fiéis aos documentos? Um Claude "juiz"
               compara com uma resposta de referência (LLM-as-judge). (usa Claude)

Exemplos:
    python -m evals.rodar recuperacao
    python -m evals.rodar extracao --limite 5
    python -m evals.rodar todas
    python -m evals.rodar recuperacao --minimo 0.8   # falha (exit 1) se hit@3 < 80%: usado no CI
"""
import argparse
import json
import sys
import time
import unicodedata
from pathlib import Path

from pydantic import BaseModel, Field

from app.config import get_settings
from app.db import Repositorio
from app.embeddings import criar_embedder
from app.llm import ClaudeClient
from app.rag import ServicoRAG
from app.schemas import FiltrosImovel

PASTA = Path(__file__).resolve().parent
DADOS = PASTA / "dados"
RESULTADOS = PASTA / "resultados"


def ler(nome: str, limite: int | None = None) -> list[dict]:
    linhas = [json.loads(l) for l in (DADOS / nome).read_text(encoding="utf-8").splitlines() if l.strip()]
    return linhas[:limite] if limite else linhas


def normalizar(v):
    if isinstance(v, str):
        v = unicodedata.normalize("NFKD", v.strip().lower())
        return "".join(c for c in v if not unicodedata.combining(c))
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


# ---------- métricas (funções puras, testadas em tests/test_evals.py) ----------

def posicao(encontrados: list[str], esperados: list[str]) -> int | None:
    """Posição (1, 2, 3...) do primeiro item esperado na lista retornada, ou None."""
    for i, item in enumerate(encontrados, start=1):
        if item in esperados:
            return i
    return None


def metricas_recuperacao(posicoes: list[int | None]) -> dict:
    """hit@k = % de perguntas com o item certo entre os k primeiros.
    MRR = média de 1/posição: premia quando o certo vem em 1º."""
    n = len(posicoes) or 1
    return {
        "n": len(posicoes),
        "hit@1": round(sum(1 for p in posicoes if p == 1) / n, 3),
        "hit@3": round(sum(1 for p in posicoes if p and p <= 3) / n, 3),
        "mrr": round(sum(1 / p for p in posicoes if p) / n, 3),
    }


def comparar_extracao(esperado: dict, obtido: dict) -> dict[str, bool]:
    """Compara só os campos que o caso definiu. Texto sem acento e sem caixa; números exatos."""
    return {campo: normalizar(obtido.get(campo)) == normalizar(valor) for campo, valor in esperado.items()}


# ---------- suítes ----------

def suite_recuperacao(rag: ServicoRAG, limite=None) -> dict:
    detalhes, pos_docs, pos_imoveis = [], [], []
    for caso in ler("recuperacao_documentos.jsonl", limite):
        trechos = rag.repo.buscar_trechos(rag.embedder.embed_consulta(caso["pergunta"]), 3)
        fontes = [t.fonte for t in trechos]
        p = posicao(fontes, [caso["fonte"]])
        pos_docs.append(p)
        detalhes.append({"tipo": "documento", "pergunta": caso["pergunta"], "esperado": caso["fonte"],
                         "obtido": fontes, "posicao": p})
    for caso in ler("recuperacao_imoveis.jsonl", limite):
        achados = rag.buscar_imoveis(caso["consulta"], FiltrosImovel(**caso["filtros"]), limite=3)
        codigos = [i.codigo for i in achados]
        p = posicao(codigos, caso["esperados"])
        pos_imoveis.append(p)
        detalhes.append({"tipo": "imovel", "consulta": caso["consulta"], "esperado": caso["esperados"],
                         "obtido": codigos, "posicao": p})
    return {
        "embedder": rag.embedder.nome,
        "documentos": metricas_recuperacao(pos_docs),
        "imoveis": metricas_recuperacao(pos_imoveis),
        "custo_usd": 0.0,
        "detalhes": detalhes,
    }


def suite_extracao(claude: ClaudeClient, limite=None) -> dict:
    detalhes, acertos_por_campo, casos_perfeitos, custo = [], {}, 0, 0.0
    for caso in ler("extracao.jsonl", limite):
        analise, uso = claude.analisar_mensagem(caso["mensagem"])
        custo += uso.custo_usd
        obtido = analise.model_dump(mode="json")
        cmp = comparar_extracao(caso["esperado"], obtido)
        for campo, ok in cmp.items():
            acertos_por_campo.setdefault(campo, []).append(ok)
        casos_perfeitos += all(cmp.values())
        detalhes.append({"mensagem": caso["mensagem"], "esperado": caso["esperado"],
                         "obtido": {k: obtido.get(k) for k in caso["esperado"]}, "acertos": cmp})
    n = len(detalhes) or 1
    return {
        "casos_100_por_cento": round(casos_perfeitos / n, 3),
        "acuracia_por_campo": {c: round(sum(v) / len(v), 3) for c, v in sorted(acertos_por_campo.items())},
        "custo_usd": round(custo, 6),
        "detalhes": detalhes,
    }


class Julgamento(BaseModel):
    """O que o juiz avalia em cada resposta."""

    correta: bool = Field(description="A resposta transmite a mesma informação essencial da referência")
    fiel_aos_documentos: bool = Field(description="Não afirma nada que não esteja nos trechos fornecidos")
    justificativa: str = Field(description="Uma frase explicando a nota")


SYSTEM_JUIZ = """Você avalia respostas de um assistente de imobiliária.
Receberá a pergunta, os trechos de documento que o assistente recebeu, a resposta de referência
(escrita por um humano) e a resposta do assistente.
- correta: a resposta do assistente transmite a informação essencial da referência? Diferenças de
  estilo não importam. Se a referência diz que a informação não existe, a resposta só é correta se
  o assistente admitir que não sabe ou encaminhar a um humano, sem inventar.
- fiel_aos_documentos: toda afirmação factual da resposta está apoiada nos trechos?
Seja rigoroso e objetivo."""


def suite_respostas(rag: ServicoRAG, juiz: ClaudeClient, limite=None) -> dict:
    detalhes, custo = [], 0.0
    for caso in ler("respostas.jsonl", limite):
        resposta, trechos, uso = rag.responder(caso["pergunta"])
        custo += uso.custo_usd if uso else 0
        entrada = (
            f"<pergunta>{caso['pergunta']}</pergunta>\n"
            f"<trechos>\n" + "\n".join(t.conteudo for t in trechos) + "\n</trechos>\n"
            f"<referencia>{caso['referencia']}</referencia>\n"
            f"<resposta_do_assistente>{resposta.resposta}</resposta_do_assistente>"
        )
        nota, uso_juiz = juiz._parse("juiz_eval", SYSTEM_JUIZ, entrada, Julgamento)
        custo += uso_juiz.custo_usd
        detalhes.append({
            "pergunta": caso["pergunta"],
            "fora_do_escopo": caso["fora_do_escopo"],
            "resposta": resposta.resposta,
            "encontrou_resposta": resposta.encontrou_resposta,
            "fontes": resposta.fontes,
            **nota.model_dump(),
        })
    n = len(detalhes) or 1
    fora = [d for d in detalhes if d["fora_do_escopo"]]
    return {
        "corretas": round(sum(d["correta"] for d in detalhes) / n, 3),
        "fieis_aos_documentos": round(sum(d["fiel_aos_documentos"] for d in detalhes) / n, 3),
        "admitiu_nao_saber_fora_do_escopo": round(
            sum(not d["encontrou_resposta"] for d in fora) / len(fora), 3) if fora else None,
        "custo_usd": round(custo, 6),
        "detalhes": detalhes,
    }


def imprimir(nome: str, r: dict) -> None:
    resumo = {k: v for k, v in r.items() if k != "detalhes"}
    print(f"\n=== {nome} ===")
    print(json.dumps(resumo, ensure_ascii=False, indent=2))
    falhas = [d for d in r["detalhes"] if d.get("posicao", 1) is None or d.get("correta") is False
              or (d.get("acertos") and not all(d["acertos"].values()))]
    for d in falhas[:10]:
        print("  ✗", json.dumps({k: v for k, v in d.items() if k not in ("justificativa",)}, ensure_ascii=False))


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("suite", choices=["recuperacao", "extracao", "respostas", "todas"])
    p.add_argument("--limite", type=int, help="rodar só os N primeiros casos (economiza)")
    p.add_argument("--minimo", type=float, help="hit@3 mínimo de documentos; abaixo disso sai com erro")
    args = p.parse_args(argv)

    s = get_settings()
    repo = Repositorio(s.database_url)
    precisa_claude = args.suite in ("extracao", "respostas", "todas")
    claude = ClaudeClient(s.model, s.effort, registrar=repo.registrar_chamada) if precisa_claude else None
    rag = ServicoRAG(repo, criar_embedder(s.embeddings_provider), claude, top_k=s.rag_top_k)

    resultados = {}
    if args.suite in ("recuperacao", "todas"):
        resultados["recuperacao"] = suite_recuperacao(rag, args.limite)
    if args.suite in ("extracao", "todas"):
        resultados["extracao"] = suite_extracao(claude, args.limite)
    if args.suite in ("respostas", "todas"):
        juiz = ClaudeClient(s.model, "medium", registrar=repo.registrar_chamada)
        resultados["respostas"] = suite_respostas(rag, juiz, args.limite)

    RESULTADOS.mkdir(exist_ok=True)
    arquivo = RESULTADOS / f"{time.strftime('%Y%m%d-%H%M%S')}-{args.suite}.json"
    arquivo.write_text(json.dumps({"modelo": s.model, **resultados}, ensure_ascii=False, indent=2), encoding="utf-8")
    for nome, r in resultados.items():
        imprimir(nome, r)
    print(f"\nResultado completo salvo em {arquivo.relative_to(PASTA.parent)}")

    if args.minimo is not None and "recuperacao" in resultados:
        hit3 = resultados["recuperacao"]["documentos"]["hit@3"]
        if hit3 < args.minimo:
            print(f"\nFALHOU: hit@3 de documentos = {hit3} < mínimo {args.minimo}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
