"""SQL de compra e compra_item. Toda função recebe a conexão da transação chamadora."""

_VALOR_ITENS = "COALESCE((SELECT SUM(ci.quantidade * ci.custo_unitario) FROM compra_item ci WHERE ci.compra_id = c.id), 0)"


def criar(conn, fornecedor_id: int, vencimento, observacao, criado_por: int, em) -> dict:
    return conn.execute(
        """
        INSERT INTO compra (fornecedor_id, vencimento, observacao, criado_por, criado_em, atualizado_em)
        VALUES (%s, %s, %s, %s, %s, %s) RETURNING *
        """,
        (fornecedor_id, vencimento, observacao, criado_por, em, em),
    ).fetchone()


def travar(conn, compra_id: int) -> dict | None:
    """Trava a compra até o fim da transação; quem chegar depois espera e lê o status já atualizado."""
    return conn.execute("SELECT * FROM compra WHERE id = %s FOR UPDATE", (compra_id,)).fetchone()


def atualizar_cabecalho(conn, compra_id: int, fornecedor_id: int, vencimento, observacao, em) -> dict:
    return conn.execute(
        "UPDATE compra SET fornecedor_id = %s, vencimento = %s, observacao = %s, atualizado_em = %s WHERE id = %s RETURNING *",
        (fornecedor_id, vencimento, observacao, em, compra_id),
    ).fetchone()


def marcar_recebida(conn, compra_id: int, total, recebido_por: int, em) -> dict:
    return conn.execute(
        """
        UPDATE compra SET status = 'recebida', total = %s, recebido_por = %s, recebido_em = %s, atualizado_em = %s
        WHERE id = %s RETURNING *
        """,
        (total, recebido_por, em, em, compra_id),
    ).fetchone()


def marcar_cancelada(conn, compra_id: int, em) -> dict:
    return conn.execute(
        "UPDATE compra SET status = 'cancelada', atualizado_em = %s WHERE id = %s RETURNING *", (em, compra_id)
    ).fetchone()


def salvar_item(conn, compra_id: int, produto_id: int, quantidade: int, custo_unitario) -> dict:
    """Um item por produto: repetir o produto atualiza quantidade e custo."""
    return conn.execute(
        """
        INSERT INTO compra_item (compra_id, produto_id, quantidade, custo_unitario)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (compra_id, produto_id)
        DO UPDATE SET quantidade = EXCLUDED.quantidade, custo_unitario = EXCLUDED.custo_unitario
        RETURNING *
        """,
        (compra_id, produto_id, quantidade, custo_unitario),
    ).fetchone()


def remover_item(conn, compra_id: int, produto_id: int) -> int:
    return conn.execute(
        "DELETE FROM compra_item WHERE compra_id = %s AND produto_id = %s", (compra_id, produto_id)
    ).rowcount


def itens(conn, compra_id: int) -> list[dict]:
    return conn.execute(
        """
        SELECT ci.*, p.codigo AS produto_codigo, p.nome AS produto_nome, p.ativo AS produto_ativo,
               ci.quantidade * ci.custo_unitario AS subtotal
        FROM compra_item ci JOIN produto p ON p.id = ci.produto_id
        WHERE ci.compra_id = %s
        ORDER BY ci.produto_id
        """,
        (compra_id,),
    ).fetchall()


def com_fornecedor(conn, compra_id: int) -> dict | None:
    return conn.execute(
        f"""
        SELECT c.*, f.nome AS fornecedor_nome, f.ativo AS fornecedor_ativo,
               {_VALOR_ITENS} AS valor_itens,
               u.nome AS criado_por_nome, r.nome AS recebido_por_nome
        FROM compra c
        JOIN fornecedor f ON f.id = c.fornecedor_id
        JOIN usuario u ON u.id = c.criado_por
        LEFT JOIN usuario r ON r.id = c.recebido_por
        WHERE c.id = %s
        """,
        (compra_id,),
    ).fetchone()


def listar(conn, fornecedor_id: int | None = None, status: str | None = None, limite: int = 200) -> list[dict]:
    """Mais recentes primeiro. `valor` é o total fixado no recebimento ou, antes dele, a soma dos itens."""
    return conn.execute(
        f"""
        SELECT c.id, c.status, c.vencimento, c.criado_em, c.recebido_em, c.fornecedor_id,
               f.nome AS fornecedor_nome,
               (SELECT count(*) FROM compra_item ci WHERE ci.compra_id = c.id) AS qtd_itens,
               COALESCE(c.total, {_VALOR_ITENS}) AS valor,
               t.status AS titulo_status
        FROM compra c
        JOIN fornecedor f ON f.id = c.fornecedor_id
        LEFT JOIN titulo t ON t.compra_id = c.id
        WHERE (%(fornecedor)s::bigint IS NULL OR c.fornecedor_id = %(fornecedor)s)
          AND (%(status)s::text IS NULL OR c.status = %(status)s)
        ORDER BY c.criado_em DESC, c.id DESC
        LIMIT %(limite)s
        """,
        {"fornecedor": fornecedor_id, "status": status, "limite": limite},
    ).fetchall()


def resumo_por_fornecedor(conn, hoje) -> list[dict]:
    """Por fornecedor, três posições que não se misturam:
    pedido em aberto (pedido, ainda não recebido), a pagar (recebido e não quitado) e total já comprado."""
    return conn.execute(
        """
        SELECT f.id, f.nome, f.ativo,
               COALESCE(ab.qtd, 0)    AS pedidos_abertos,
               COALESCE(ab.valor, 0)  AS valor_pedidos_abertos,
               COALESCE(ap.qtd, 0)    AS titulos_abertos,
               COALESCE(ap.valor, 0)  AS a_pagar,
               COALESCE(ap.vencido, 0) AS vencido,
               COALESCE(rc.qtd, 0)    AS compras_recebidas,
               COALESCE(rc.valor, 0)  AS total_comprado
        FROM fornecedor f
        LEFT JOIN (
            SELECT c.fornecedor_id, count(DISTINCT c.id) AS qtd, COALESCE(SUM(ci.quantidade * ci.custo_unitario), 0) AS valor
            FROM compra c LEFT JOIN compra_item ci ON ci.compra_id = c.id
            WHERE c.status = 'aberta' GROUP BY c.fornecedor_id
        ) ab ON ab.fornecedor_id = f.id
        LEFT JOIN (
            SELECT fornecedor_id, count(*) AS qtd, SUM(valor) AS valor,
                   COALESCE(SUM(valor) FILTER (WHERE vencimento < %(hoje)s), 0) AS vencido
            FROM titulo WHERE tipo = 'pagar' AND status = 'aberto' AND fornecedor_id IS NOT NULL
            GROUP BY fornecedor_id
        ) ap ON ap.fornecedor_id = f.id
        LEFT JOIN (
            SELECT fornecedor_id, count(*) AS qtd, SUM(total) AS valor
            FROM compra WHERE status = 'recebida' GROUP BY fornecedor_id
        ) rc ON rc.fornecedor_id = f.id
        ORDER BY ap.valor DESC NULLS LAST, lower(f.nome), f.id
        """,
        {"hoje": hoje},
    ).fetchall()
