"""Converse com o agente pelo terminal, como se fosse o WhatsApp.

    python -m scripts.chat

Precisa do banco carregado (python -m app.ingest) e da chave da API do Claude.
"""
from app.agente import conversar
from app.main import get_agente


def main():
    agente = get_agente()
    telefone = "5519999990001"
    print("Assistente Imobiliária Horizonte (fictícia). Ctrl+C para sair.\n")
    while True:
        try:
            msg = input("você > ").strip()
        except (KeyboardInterrupt, EOFError):
            break
        if not msg:
            continue
        r = conversar(agente, telefone, msg)
        print(f"\nassistente > {r['resposta']}")
        extras = [f"rota={r['rota']}", f"custo=US$ {r['custo_usd']:.4f}"]
        if r["imoveis"]:
            extras.append("imóveis=" + ", ".join(i.codigo for i in r["imoveis"]))
        if r["fontes"]:
            extras.append("fontes=" + ", ".join(r["fontes"]))
        if r["precisa_humano"]:
            extras.append("ENCAMINHAR PARA CORRETOR")
        print(f"   [{' | '.join(extras)}]\n")


if __name__ == "__main__":
    main()
