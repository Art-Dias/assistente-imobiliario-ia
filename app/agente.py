"""Etapa 3: o agente de atendimento, montado como um grafo com LangGraph.

    START → analisar ─┬─ comprar/alugar  → buscar_imoveis ─┐
                      ├─ agendar_visita  → agendar_visita ─┼→ redigir_resposta → END
                      ├─ outro ────────────────────────────┘
                      └─ duvida_contrato → responder_duvida → END

Ideia central: o LLM *classifica* (nó analisar) e *escreve* (nós de resposta),
mas quem decide o caminho é o código (a função `escolher_rota`). Isso deixa o
fluxo previsível, testável e fácil de explicar. É um agente do tipo "workflow":
o modelo não sai chamando ferramentas à vontade.

Memória: o grafo é compilado com um *checkpointer*. Cada telefone é uma
`thread_id`; o estado (histórico e perfil do cliente) é salvo depois de cada
mensagem e recarregado na próxima. Por isso o cliente pode mandar
"e com 3 quartos?" e o agente entende que é a mesma busca.
"""
import json
import operator
import re
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from .db import Repositorio
from .llm import ClaudeClient
from .rag import ServicoRAG
from .schemas import FiltrosImovel, Imovel

CODIGO_IMOVEL = re.compile(r"\bIMV-?\s?(\d{3})\b", re.I)


class Estado(TypedDict, total=False):
    # Campos com reducer (operator.add) ACUMULAM entre mensagens; os demais são sobrescritos.
    historico: Annotated[list[dict], operator.add]
    custos: Annotated[list[float], operator.add]
    telefone: str
    mensagem: str
    perfil: dict            # o que já sabemos do cliente (cidade, orçamento...), mesclado a cada turno
    intencao: str
    imoveis: list[dict]
    fontes: list[str]
    visita: dict | None
    ultimos_codigos: list[str]  # imóveis sugeridos por último ("quero visitar o primeiro")
    resposta: str
    precisa_humano: bool
    rota: str


def _mesclar_perfil(perfil: dict, analise: dict) -> dict:
    """Campos novos sobrescrevem; campos que o cliente não repetiu (None) são mantidos."""
    novo = dict(perfil)
    for campo in ("tipo_imovel", "cidade", "bairro", "quartos_min", "orcamento_max_reais"):
        if analise.get(campo) is not None:
            novo[campo] = analise[campo]
    if analise["intencao"] in ("comprar", "alugar"):
        novo["finalidade"] = "venda" if analise["intencao"] == "comprar" else "aluguel"
    novo["resumo"] = analise["resumo"]
    return novo


def criar_agente(claude: ClaudeClient, rag: ServicoRAG, repo: Repositorio, checkpointer=None):
    def analisar(estado: Estado) -> dict:
        perfil = estado.get("perfil", {})
        contexto = json.dumps(perfil, ensure_ascii=False) if perfil else None
        analise, uso = claude.analisar_mensagem(estado["mensagem"], contexto=contexto)
        a = analise.model_dump(mode="json")
        return {
            "intencao": a["intencao"],
            "perfil": _mesclar_perfil(perfil, a),
            "historico": [{"papel": "cliente", "texto": estado["mensagem"]}],
            "custos": [uso.custo_usd],
            # limpa o que é só do turno anterior
            "imoveis": [], "fontes": [], "visita": None, "precisa_humano": False,
        }

    def escolher_rota(estado: Estado) -> str:
        return {
            "comprar": "buscar_imoveis",
            "alugar": "buscar_imoveis",
            "agendar_visita": "agendar_visita",
            "duvida_contrato": "responder_duvida",
        }.get(estado["intencao"], "redigir_resposta")

    def buscar_imoveis(estado: Estado) -> dict:
        p = estado["perfil"]
        filtros = FiltrosImovel(
            finalidade=p.get("finalidade"),
            cidade=p.get("cidade"),
            quartos_min=p.get("quartos_min"),
            preco_max=p.get("orcamento_max_reais"),
        )
        achados = rag.buscar_imoveis(p.get("resumo") or estado["mensagem"], filtros, limite=3)
        return {
            "rota": "buscar_imoveis",
            "imoveis": [i.model_dump(mode="json") for i in achados],
            "ultimos_codigos": [i.codigo for i in achados] or estado.get("ultimos_codigos", []),
        }

    def agendar_visita(estado: Estado) -> dict:
        achado = CODIGO_IMOVEL.search(estado["mensagem"])
        codigo = f"IMV-{achado.group(1)}" if achado else None
        if not codigo and len(estado.get("ultimos_codigos", [])) == 1:
            codigo = estado["ultimos_codigos"][0]  # só sugerimos um: não há ambiguidade
        if not codigo or not repo.obter_imovel(codigo):
            return {"rota": "agendar_visita", "visita": {"status": "falta_codigo"}}
        visita = repo.registrar_visita(estado["telefone"], codigo, preferencia=estado["mensagem"])
        return {"rota": "agendar_visita", "visita": visita}

    def responder_duvida(estado: Estado) -> dict:
        resposta, _, uso = rag.responder(estado["mensagem"])
        return {
            "rota": "responder_duvida",
            "resposta": resposta.resposta,
            "fontes": resposta.fontes,
            "precisa_humano": not resposta.encontrou_resposta,
            "custos": [uso.custo_usd] if uso else [],
            "historico": [{"papel": "assistente", "texto": resposta.resposta}],
        }

    def redigir_resposta(estado: Estado) -> dict:
        contexto = {
            "ultimas_mensagens": estado.get("historico", [])[-6:],
            "perfil_do_cliente": estado.get("perfil", {}),
            "intencao_da_mensagem_atual": estado["intencao"],
            "imoveis_encontrados": [
                {k: i[k] for k in ("codigo", "titulo", "bairro", "cidade", "quartos", "preco", "finalidade")}
                for i in estado.get("imoveis", [])
            ],
            "visita": estado.get("visita"),
        }
        if estado.get("visita", {}) and estado["visita"].get("status") == "solicitada":
            contexto["instrucao"] = "Confirme que o pedido de visita foi registrado e que um corretor confirmará o horário."
        elif estado.get("visita"):
            contexto["instrucao"] = "Pergunte o código do imóvel que o cliente quer visitar (ex.: IMV-001)."
        r, uso = claude.redigir_resposta(json.dumps(contexto, ensure_ascii=False, default=str))
        return {
            "rota": estado.get("rota") or "conversa",
            "resposta": r.mensagem,
            "precisa_humano": r.precisa_humano,
            "custos": [uso.custo_usd],
            "historico": [{"papel": "assistente", "texto": r.mensagem}],
        }

    g = StateGraph(Estado)
    g.add_node("analisar", analisar)
    g.add_node("buscar_imoveis", buscar_imoveis)
    g.add_node("agendar_visita", agendar_visita)
    g.add_node("responder_duvida", responder_duvida)
    g.add_node("redigir_resposta", redigir_resposta)

    g.add_edge(START, "analisar")
    g.add_conditional_edges("analisar", escolher_rota,
                            ["buscar_imoveis", "agendar_visita", "responder_duvida", "redigir_resposta"])
    g.add_edge("buscar_imoveis", "redigir_resposta")
    g.add_edge("agendar_visita", "redigir_resposta")
    g.add_edge("responder_duvida", END)
    g.add_edge("redigir_resposta", END)

    # InMemorySaver: memória no processo (some ao reiniciar). Em produção:
    # PostgresSaver do pacote langgraph-checkpoint-postgres, no mesmo banco.
    return g.compile(checkpointer=checkpointer or InMemorySaver())


def conversar(agente, telefone: str, mensagem: str) -> dict[str, Any]:
    """Processa uma mensagem e devolve só o que interessa para quem chamou."""
    config = {"configurable": {"thread_id": telefone}}
    custos_antes = len(agente.get_state(config).values.get("custos", []))
    # "rota": "" zera a rota do turno anterior
    estado = agente.invoke({"telefone": telefone, "mensagem": mensagem, "rota": ""}, config)
    return {
        "resposta": estado["resposta"],
        "rota": estado["rota"],
        "precisa_humano": estado.get("precisa_humano", False),
        "imoveis": [Imovel(**i) for i in estado.get("imoveis", [])],
        "fontes": estado.get("fontes", []),
        "visita": estado.get("visita"),
        "custo_usd": round(sum(estado["custos"][custos_antes:]), 6),
    }
