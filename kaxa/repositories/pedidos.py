"""SQL de pedido e orçamento. Toda função recebe a conexão da transação chamadora."""


def travar(conn, pedido_id: int) -> dict | None:
    """Trava o pedido até o fim da transação: duas conversões simultâneas esperam uma pela outra."""
    return conn.execute("SELECT * FROM pedido WHERE id = %s FOR UPDATE", (pedido_id,)).fetchone()


def itens(conn, pedido_id: int) -> list[dict]:
    return conn.execute(
        """
        SELECT pi.*, p.codigo AS produto_codigo, p.nome AS produto_nome,
               pi.quantidade * pi.preco_unitario AS subtotal
        FROM pedido_item pi JOIN produto p ON p.id = pi.produto_id
        WHERE pi.pedido_id = %s
        ORDER BY pi.produto_id
        """,
        (pedido_id,),
    ).fetchall()


def marcar_convertido(conn, pedido_id: int, em) -> dict:
    return conn.execute(
        "UPDATE pedido SET status = 'convertido', atualizado_em = %s WHERE id = %s RETURNING *", (em, pedido_id)
    ).fetchone()


_TOTAL = "COALESCE((SELECT SUM(pi.quantidade * pi.preco_unitario) FROM pedido_item pi WHERE pi.pedido_id = p.id), 0)"


def criar(conn, tipo: str, cliente_id: int | None, observacao: str | None, criado_por: int, em) -> dict:
    return conn.execute(
        """
        INSERT INTO pedido (tipo, cliente_id, observacao, criado_por, criado_em, atualizado_em)
        VALUES (%s, %s, %s, %s, %s, %s) RETURNING *
        """,
        (tipo, cliente_id, observacao, criado_por, em, em),
    ).fetchone()


def inserir_item(conn, pedido_id: int, produto_id: int, quantidade: int, preco_unitario) -> dict:
    return conn.execute(
        """
        INSERT INTO pedido_item (pedido_id, produto_id, quantidade, preco_unitario)
        VALUES (%s, %s, %s, %s) RETURNING *
        """,
        (pedido_id, produto_id, quantidade, preco_unitario),
    ).fetchone()


def marcar_cancelado(conn, pedido_id: int, em) -> dict:
    return conn.execute(
        "UPDATE pedido SET status = 'cancelado', atualizado_em = %s WHERE id = %s RETURNING *", (em, pedido_id)
    ).fetchone()


def com_cliente(conn, pedido_id: int) -> dict | None:
    return conn.execute(
        f"""
        SELECT p.*, c.nome AS cliente_nome, u.nome AS criado_por_nome, {_TOTAL} AS total,
               v.id AS venda_id
        FROM pedido p
        LEFT JOIN cliente c ON c.id = p.cliente_id
        JOIN usuario u ON u.id = p.criado_por
        LEFT JOIN venda v ON v.pedido_id = p.id
        WHERE p.id = %s
        """,
        (pedido_id,),
    ).fetchone()


def listar(conn, status: str | None = None, tipo: str | None = None, limite: int = 200, criado_por: int | None = None) -> list[dict]:
    return conn.execute(
        f"""
        SELECT p.id, p.tipo, p.status, p.criado_em, p.cliente_id, c.nome AS cliente_nome, {_TOTAL} AS total,
               (SELECT count(*) FROM pedido_item pi WHERE pi.pedido_id = p.id) AS qtd_itens
        FROM pedido p LEFT JOIN cliente c ON c.id = p.cliente_id
        WHERE (%(status)s::text IS NULL OR p.status = %(status)s)
          AND (%(tipo)s::text IS NULL OR p.tipo = %(tipo)s)
          AND (%(criado_por)s::bigint IS NULL OR p.criado_por = %(criado_por)s)
        ORDER BY p.criado_em DESC, p.id DESC
        LIMIT %(limite)s
        """,
        {"status": status, "tipo": tipo, "limite": limite, "criado_por": criado_por},
    ).fetchall()
