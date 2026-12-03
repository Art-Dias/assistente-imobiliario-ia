"""Acesso ao Postgres + pgvector.

pgvector é uma extensão do Postgres que adiciona o tipo `vector` e operadores de
distância. Vantagem sobre um banco vetorial separado: os imóveis, os filtros (preço,
cidade, quartos) e os vetores ficam no mesmo lugar, numa única consulta SQL.

Operador usado: `<=>` = distância de cosseno (0 = mesmo sentido, 2 = opostos).
Similaridade = 1 - distância.
"""
from contextlib import contextmanager

import numpy as np
import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row

from .schemas import FiltrosImovel, Imovel, Trecho


def schema_sql(dim: int) -> str:
    return f"""
    CREATE EXTENSION IF NOT EXISTS vector;

    CREATE TABLE IF NOT EXISTS imoveis (
        codigo      text PRIMARY KEY,
        titulo      text NOT NULL,
        tipo        text NOT NULL,
        finalidade  text NOT NULL CHECK (finalidade IN ('venda', 'aluguel')),
        cidade      text NOT NULL,
        bairro      text NOT NULL,
        quartos     int  NOT NULL,
        vagas       int  NOT NULL,
        area_m2     numeric NOT NULL,
        preco       numeric NOT NULL,
        condominio  numeric NOT NULL DEFAULT 0,
        aceita_pet  boolean NOT NULL,
        descricao   text NOT NULL,
        embedding   vector({dim}) NOT NULL
    );

    CREATE TABLE IF NOT EXISTS trechos (
        id        serial PRIMARY KEY,
        fonte     text NOT NULL,
        secao     text NOT NULL,
        conteudo  text NOT NULL,
        embedding vector({dim}) NOT NULL
    );

    -- Etapa 3: pedidos de visita registrados pelo agente
    CREATE TABLE IF NOT EXISTS visitas (
        id          serial PRIMARY KEY,
        telefone    text NOT NULL,
        codigo      text NOT NULL REFERENCES imoveis(codigo),
        preferencia text NOT NULL,
        status      text NOT NULL DEFAULT 'solicitada',
        criado_em   timestamptz NOT NULL DEFAULT now()
    );

    -- Etapa 5: cada chamada ao Claude (para custo, latência e taxa de erro)
    CREATE TABLE IF NOT EXISTS llm_chamadas (
        id             bigserial PRIMARY KEY,
        criado_em      timestamptz NOT NULL DEFAULT now(),
        operacao       text NOT NULL,
        modelo         text NOT NULL,
        tokens_entrada int NOT NULL,
        tokens_saida   int NOT NULL,
        custo_usd      numeric(12, 6) NOT NULL,
        latencia_ms    numeric(10, 1) NOT NULL,
        erro           text
    );

    -- HNSW: índice de vizinhos aproximados. Com milhares de linhas, evita comparar
    -- a consulta com todos os vetores. Com 20 imóveis não faz diferença, mas é o padrão real.
    CREATE INDEX IF NOT EXISTS imoveis_embedding_idx ON imoveis USING hnsw (embedding vector_cosine_ops);
    CREATE INDEX IF NOT EXISTS trechos_embedding_idx ON trechos USING hnsw (embedding vector_cosine_ops);
    """


def schema_llm_chamadas() -> str:
    """Só a tabela de monitoramento (para existir mesmo antes da primeira carga)."""
    sql = schema_sql(1)
    inicio = sql.index("CREATE TABLE IF NOT EXISTS llm_chamadas")
    return sql[inicio : sql.index(");", inicio) + 2]


class Repositorio:
    def __init__(self, database_url: str):
        self.database_url = database_url

    @contextmanager
    def conexao(self):
        with psycopg.connect(self.database_url, row_factory=dict_row) as conn:
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            register_vector(conn)
            yield conn

    # ---------- carga (usado pelo app/ingest.py) ----------

    def recriar_schema(self, dim: int) -> None:
        with self.conexao() as conn:
            conn.execute("DROP TABLE IF EXISTS visitas, imoveis, trechos CASCADE")
            conn.execute(schema_sql(dim))

    def inserir_imoveis(self, imoveis: list[dict], vetores: list[list[float]]) -> None:
        with self.conexao() as conn, conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO imoveis (codigo, titulo, tipo, finalidade, cidade, bairro, quartos, vagas,
                       area_m2, preco, condominio, aceita_pet, descricao, embedding)
                   VALUES (%(codigo)s, %(titulo)s, %(tipo)s, %(finalidade)s, %(cidade)s, %(bairro)s,
                       %(quartos)s, %(vagas)s, %(area_m2)s, %(preco)s, %(condominio)s, %(aceita_pet)s,
                       %(descricao)s, %(embedding)s)""",
                [{**i, "embedding": np.array(v)} for i, v in zip(imoveis, vetores)],
            )

    def inserir_trechos(self, trechos: list[dict], vetores: list[list[float]]) -> None:
        with self.conexao() as conn, conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO trechos (fonte, secao, conteudo, embedding) VALUES (%s, %s, %s, %s)",
                [(t["fonte"], t["secao"], t["conteudo"], np.array(v)) for t, v in zip(trechos, vetores)],
            )

    # ---------- consultas ----------

    def buscar_imoveis(self, vetor: list[float], filtros: FiltrosImovel, limite: int = 5) -> list[Imovel]:
        """Busca híbrida: filtros exatos no WHERE + ordenação por significado no ORDER BY."""
        where, params = [], {"v": np.array(vetor), "limite": limite}
        if filtros.finalidade:
            where.append("finalidade = %(finalidade)s")
            params["finalidade"] = filtros.finalidade.value
        if filtros.tipo:
            where.append("tipo ILIKE %(tipo)s")
            params["tipo"] = filtros.tipo
        if filtros.cidade:
            where.append("lower(cidade) = lower(%(cidade)s)")
            params["cidade"] = filtros.cidade
        if filtros.quartos_min is not None:
            where.append("quartos >= %(quartos_min)s")
            params["quartos_min"] = filtros.quartos_min
        if filtros.preco_max is not None:
            where.append("preco <= %(preco_max)s")
            params["preco_max"] = filtros.preco_max
        if filtros.aceita_pet is not None:
            where.append("aceita_pet = %(aceita_pet)s")
            params["aceita_pet"] = filtros.aceita_pet

        sql = f"""
            SELECT *, 1 - (embedding <=> %(v)s) AS similaridade
            FROM imoveis
            {"WHERE " + " AND ".join(where) if where else ""}
            ORDER BY embedding <=> %(v)s
            LIMIT %(limite)s
        """
        with self.conexao() as conn:
            linhas = conn.execute(sql, params).fetchall()
        return [Imovel(**{k: v for k, v in linha.items() if k != "embedding"}) for linha in linhas]

    def obter_imovel(self, codigo: str) -> Imovel | None:
        with self.conexao() as conn:
            linha = conn.execute("SELECT * FROM imoveis WHERE codigo = %s", (codigo.upper(),)).fetchone()
        if not linha:
            return None
        linha.pop("embedding")
        return Imovel(**linha)

    def buscar_trechos(self, vetor: list[float], limite: int = 4) -> list[Trecho]:
        with self.conexao() as conn:
            linhas = conn.execute(
                """SELECT fonte, secao, conteudo, 1 - (embedding <=> %(v)s) AS similaridade
                   FROM trechos ORDER BY embedding <=> %(v)s LIMIT %(limite)s""",
                {"v": np.array(vetor), "limite": limite},
            ).fetchall()
        return [Trecho(**linha) for linha in linhas]

    def registrar_visita(self, telefone: str, codigo: str, preferencia: str) -> dict:
        with self.conexao() as conn:
            return conn.execute(
                """INSERT INTO visitas (telefone, codigo, preferencia) VALUES (%s, %s, %s)
                   RETURNING id, telefone, codigo, preferencia, status""",
                (telefone, codigo.upper(), preferencia),
            ).fetchone()

    # ---------- Etapa 5: monitoramento ----------

    def registrar_chamada(self, uso) -> None:
        with self.conexao() as conn:
            conn.execute(schema_llm_chamadas())
            conn.execute(
                """INSERT INTO llm_chamadas (operacao, modelo, tokens_entrada, tokens_saida, custo_usd, latencia_ms, erro)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (uso.operacao, uso.modelo, uso.tokens_entrada, uso.tokens_saida, uso.custo_usd, uso.latencia_ms, uso.erro),
            )

    def metricas(self, horas: int = 24) -> list[dict]:
        """Resumo por operação: volume, custo, latência p50/p95 e taxa de erro."""
        with self.conexao() as conn:
            conn.execute(schema_llm_chamadas())
            return conn.execute(
                """SELECT operacao,
                          count(*)                                                   AS chamadas,
                          round(sum(custo_usd), 6)::float                            AS custo_total_usd,
                          round(avg(custo_usd), 6)::float                            AS custo_medio_usd,
                          round(avg(tokens_entrada))::int                            AS tokens_entrada_medio,
                          round(avg(tokens_saida))::int                              AS tokens_saida_medio,
                          percentile_cont(0.5)  WITHIN GROUP (ORDER BY latencia_ms)  AS latencia_p50_ms,
                          percentile_cont(0.95) WITHIN GROUP (ORDER BY latencia_ms)  AS latencia_p95_ms,
                          round(avg((erro IS NOT NULL)::int), 4)::float              AS taxa_erro
                   FROM llm_chamadas
                   WHERE criado_em > now() - make_interval(hours => %s)
                   GROUP BY operacao ORDER BY custo_total_usd DESC""",
                (horas,),
            ).fetchall()
