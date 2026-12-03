"""Etapa 3: o grafo do agente, com Claude falso e banco real.

O Claude falso devolve análises pré-definidas conforme palavras da mensagem.
Assim testamos a lógica do grafo (rotas, memória, visita), que é código nosso.
"""
from fastapi.testclient import TestClient

from app.agente import conversar, criar_agente
from app.llm import Uso
from app.main import app, get_agente
from app.rag import ServicoRAG
from app.schemas import LeadAnalysis, RespostaCliente, RespostaRAG

USO = Uso("claude-opus-5-5", 500, 100, 900.0)


def analise(**campos):
    base = dict(intencao="outro", tipo_imovel=None, cidade=None, bairro=None, quartos_min=None,
                orcamento_max_reais=None, urgencia="baixa", resumo="mensagem")
    return LeadAnalysis(**{**base, **campos})


class ClaudeRoteirizado:
    """Responde de acordo com palavras-chave e registra o que recebeu."""

    def __init__(self):
        self.contextos_analise = []
        self.contextos_redigir = []

    def analisar_mensagem(self, mensagem, contexto=None):
        self.contextos_analise.append(contexto)
        m = mensagem.lower()
        if "alugar" in m:
            return analise(intencao="alugar", cidade="Campinas", resumo="casa com quintal para cachorro"), USO
        if "3 quartos" in m:
            return analise(intencao="alugar", quartos_min=3, resumo="casa com quintal para cachorro, 3 quartos"), USO
        if "visitar" in m or "visita" in m:
            return analise(intencao="agendar_visita", resumo="quer visitar"), USO
        if "multa" in m or "documentos" in m:
            return analise(intencao="duvida_contrato", resumo="dúvida"), USO
        return analise(), USO

    def redigir_resposta(self, contexto):
        self.contextos_redigir.append(contexto)
        return RespostaCliente(mensagem=f"resposta #{len(self.contextos_redigir)}", precisa_humano=False), USO

    def responder_com_trechos(self, pergunta, trechos):
        return RespostaRAG(encontrou_resposta=True, resposta="Multa de 3 aluguéis proporcional.",
                           fontes=[trechos[0].fonte]), USO


def montar(repo, embedder):
    claude = ClaudeRoteirizado()
    return criar_agente(claude, ServicoRAG(repo, embedder, claude), repo), claude


def test_busca_de_imovel_respeita_filtros(repo, embedder):
    agente, _ = montar(repo, embedder)
    r = conversar(agente, "5519000000001", "quero alugar casa em Campinas com quintal pro meu cachorro")
    assert r["rota"] == "buscar_imoveis"
    assert r["imoveis"] and all(i.cidade == "Campinas" and i.finalidade == "aluguel" for i in r["imoveis"])
    assert r["imoveis"][0].codigo == "IMV-008"
    assert r["custo_usd"] > 0


def test_memoria_entre_mensagens_do_mesmo_telefone(repo, embedder):
    agente, claude = montar(repo, embedder)
    conversar(agente, "5519000000002", "quero alugar em Campinas")
    r = conversar(agente, "5519000000002", "e com 3 quartos?")
    # A 2ª mensagem não fala de cidade, mas o perfil lembra "Campinas" e "aluguel"
    assert all(i.cidade == "Campinas" and i.quartos >= 3 for i in r["imoveis"])
    assert "Campinas" in claude.contextos_analise[1]  # o Claude recebeu o que já sabíamos


def test_telefones_diferentes_nao_se_misturam(repo, embedder):
    agente, claude = montar(repo, embedder)
    conversar(agente, "5519000000003", "quero alugar em Campinas")
    conversar(agente, "5519000000004", "oi")
    assert claude.contextos_analise[1] is None  # cliente novo, sem contexto


def test_duvida_vai_para_rag_e_termina_sem_redigir(repo, embedder):
    agente, claude = montar(repo, embedder)
    r = conversar(agente, "5519000000005", "tem multa se eu sair antes do contrato?")
    assert r["rota"] == "responder_duvida"
    assert r["fontes"] and claude.contextos_redigir == []


def test_visita_com_codigo_e_registrada(repo, embedder):
    agente, claude = montar(repo, embedder)
    r = conversar(agente, "5519000000006", "quero visitar o IMV-008 sábado de manhã")
    assert r["visita"]["codigo"] == "IMV-008" and r["visita"]["status"] == "solicitada"
    assert "registrado" in claude.contextos_redigir[-1]


def test_visita_sem_codigo_pede_o_codigo(repo, embedder):
    agente, claude = montar(repo, embedder)
    r = conversar(agente, "5519000000007", "quero agendar uma visita")
    assert r["visita"] == {"status": "falta_codigo"}
    assert "código do imóvel" in claude.contextos_redigir[-1]


def test_rota_http_do_agente(repo, embedder):
    agente, _ = montar(repo, embedder)
    app.dependency_overrides[get_agente] = lambda: agente
    r = TestClient(app).post("/agente/mensagem", json={"telefone": "5519000000008", "mensagem": "oi, bom dia"})
    app.dependency_overrides.clear()
    assert r.status_code == 200 and r.json()["rota"] == "conversa"
