"""SQL de títulos financeiros. Toda função recebe a conexão da transação chamadora."""


def categoria_por_nome(conn, nome: str, tipo: str) -> dict | None:
    return conn.execute(
        "SELECT * FROM categoria_financeira WHERE lower(btrim(nome)) = lower(btrim(%s)) AND tipo = %s AND ativo",
        (nome, tipo),
    ).fetchone()


def criar_titulo(conn, dados: dict) -> dict:
    return conn.execute(
        """
        INSERT INTO titulo
            (tipo, categoria_financeira_id, descricao, valor, vencimento, compra_id, fornecedor_id, cliente_id, criado_por, criado_em)
        VALUES
            (%(tipo)s, %(categoria_financeira_id)s, %(descricao)s, %(valor)s, %(vencimento)s,
             %(compra_id)s, %(fornecedor_id)s, %(cliente_id)s, %(criado_por)s, %(criado_em)s)
        RETURNING *
        """,
        {"compra_id": None, "fornecedor_id": None, "cliente_id": None, **dados},
    ).fetchone()


def titulo_da_compra(conn, compra_id: int) -> dict | None:
    return conn.execute("SELECT * FROM titulo WHERE compra_id = %s", (compra_id,)).fetchone()
