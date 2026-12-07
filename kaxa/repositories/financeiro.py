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
            (tipo, categoria_financeira_id, descricao, valor, vencimento, compra_id, venda_id,
             fornecedor_id, cliente_id, criado_por, criado_em)
        VALUES
            (%(tipo)s, %(categoria_financeira_id)s, %(descricao)s, %(valor)s, %(vencimento)s,
             %(compra_id)s, %(venda_id)s, %(fornecedor_id)s, %(cliente_id)s, %(criado_por)s, %(criado_em)s)
        RETURNING *
        """,
        {"compra_id": None, "venda_id": None, "fornecedor_id": None, "cliente_id": None, **dados},
    ).fetchone()


def titulo_da_compra(conn, compra_id: int) -> dict | None:
    return conn.execute("SELECT * FROM titulo WHERE compra_id = %s", (compra_id,)).fetchone()


def titulo_da_venda(conn, venda_id: int) -> dict | None:
    return conn.execute("SELECT * FROM titulo WHERE venda_id = %s", (venda_id,)).fetchone()


def travar_titulo_da_venda(conn, venda_id: int) -> dict | None:
    """Trava o título da venda até o fim da transação: cancelamento e quitação disputam o mesmo título."""
    return conn.execute("SELECT * FROM titulo WHERE venda_id = %s FOR UPDATE", (venda_id,)).fetchone()


def definir_status_titulo(conn, titulo_id: int, status: str, em) -> dict:
    return conn.execute(
        "UPDATE titulo SET status = %s, atualizado_em = %s WHERE id = %s RETURNING *", (status, em, titulo_id)
    ).fetchone()


def inserir_baixa(conn, dados: dict) -> dict:
    return conn.execute(
        """
        INSERT INTO titulo_baixa
            (titulo_id, tipo, valor, ocorrido_em, venda_cancelamento_id, observacao, registrado_por, registrado_em)
        VALUES
            (%(titulo_id)s, %(tipo)s, %(valor)s, %(ocorrido_em)s, %(venda_cancelamento_id)s, %(observacao)s,
             %(registrado_por)s, %(registrado_em)s)
        RETURNING *
        """,
        {"venda_cancelamento_id": None, "observacao": None, **dados},
    ).fetchone()


def baixa_do_titulo(conn, titulo_id: int, tipo: str = "baixa") -> dict | None:
    return conn.execute(
        "SELECT * FROM titulo_baixa WHERE titulo_id = %s AND tipo = %s", (titulo_id, tipo)
    ).fetchone()
