"""SQL de venda, itens, pagamento e cancelamento. Toda função recebe a conexão da transação chamadora."""

_COLUNAS_VENDA = ("sessao_id", "cliente_id", "pedido_id", "total", "chave_idempotencia", "criado_por", "concluida_em")


def venda_por_chave(conn, chave) -> dict | None:
    return conn.execute("SELECT * FROM venda WHERE chave_idempotencia = %s", (chave,)).fetchone()


def travar_venda(conn, venda_id: int) -> dict | None:
    """Trava a venda até o fim da transação: um segundo cancelamento espera e lê o status já atualizado."""
    return conn.execute("SELECT * FROM venda WHERE id = %s FOR UPDATE", (venda_id,)).fetchone()


def criar_venda(conn, dados: dict) -> dict:
    return conn.execute(
        f"INSERT INTO venda ({', '.join(_COLUNAS_VENDA)}) VALUES ({', '.join(['%s'] * len(_COLUNAS_VENDA))}) RETURNING *",
        tuple(dados[c] for c in _COLUNAS_VENDA),
    ).fetchone()


def inserir_item(conn, venda_id: int, produto_id: int, quantidade: int, preco_unitario, custo_unitario) -> dict:
    return conn.execute(
        """
        INSERT INTO venda_item (venda_id, produto_id, quantidade, preco_unitario, custo_unitario)
        VALUES (%s, %s, %s, %s, %s) RETURNING *
        """,
        (venda_id, produto_id, quantidade, preco_unitario, custo_unitario),
    ).fetchone()


def inserir_pagamento(conn, venda_id: int, meio: str, valor, valor_recebido, referencia) -> dict:
    return conn.execute(
        """
        INSERT INTO pagamento (venda_id, meio, valor, valor_recebido, referencia)
        VALUES (%s, %s, %s, %s, %s) RETURNING *
        """,
        (venda_id, meio, valor, valor_recebido, referencia),
    ).fetchone()


def marcar_cancelada(conn, venda_id: int) -> dict:
    return conn.execute("UPDATE venda SET status = 'cancelada' WHERE id = %s RETURNING *", (venda_id,)).fetchone()


def criar_cancelamento(conn, venda_id: int, motivo: str, cancelado_por: int, em, reembolso_por, reembolso_em) -> dict:
    return conn.execute(
        """
        INSERT INTO venda_cancelamento
            (venda_id, motivo, cancelado_por, cancelado_em, reembolso_confirmado_por, reembolso_confirmado_em)
        VALUES (%s, %s, %s, %s, %s, %s) RETURNING *
        """,
        (venda_id, motivo, cancelado_por, em, reembolso_por, reembolso_em),
    ).fetchone()


def itens(conn, venda_id: int) -> list[dict]:
    return conn.execute(
        """
        SELECT vi.*, p.codigo AS produto_codigo, p.nome AS produto_nome
        FROM venda_item vi JOIN produto p ON p.id = vi.produto_id
        WHERE vi.venda_id = %s
        ORDER BY vi.produto_id
        """,
        (venda_id,),
    ).fetchall()


def pagamento(conn, venda_id: int) -> dict | None:
    return conn.execute("SELECT * FROM pagamento WHERE venda_id = %s", (venda_id,)).fetchone()


def cancelamento(conn, venda_id: int) -> dict | None:
    return conn.execute(
        """
        SELECT c.*, u.nome AS cancelado_por_nome, r.nome AS reembolso_confirmado_por_nome
        FROM venda_cancelamento c
        JOIN usuario u ON u.id = c.cancelado_por
        LEFT JOIN usuario r ON r.id = c.reembolso_confirmado_por
        WHERE c.venda_id = %s
        """,
        (venda_id,),
    ).fetchone()


_VENDA_COM_NOMES = """
    SELECT v.*, u.nome AS vendedor_nome, c.nome AS cliente_nome,
           pg.meio, pg.valor_recebido, pg.troco, pg.referencia,
           t.status AS titulo_status
    FROM venda v
    JOIN usuario u ON u.id = v.criado_por
    LEFT JOIN cliente c ON c.id = v.cliente_id
    LEFT JOIN pagamento pg ON pg.venda_id = v.id
    LEFT JOIN titulo t ON t.venda_id = v.id
"""


def com_nomes(conn, venda_id: int) -> dict | None:
    return conn.execute(_VENDA_COM_NOMES + " WHERE v.id = %s", (venda_id,)).fetchone()


def listar(
    conn, inicio=None, fim=None, sessao_id: int | None = None, status: str | None = None, limite: int = 200,
    criado_por: int | None = None,
) -> list[dict]:
    """Mais recentes primeiro. `inicio` e `fim` são momentos (fim exclusivo) em `concluida_em`;
    `criado_por` restringe às vendas de um usuário."""
    return conn.execute(
        _VENDA_COM_NOMES + """
        WHERE (%(inicio)s::timestamptz IS NULL OR v.concluida_em >= %(inicio)s)
          AND (%(fim)s::timestamptz IS NULL OR v.concluida_em < %(fim)s)
          AND (%(sessao)s::bigint IS NULL OR v.sessao_id = %(sessao)s)
          AND (%(status)s::text IS NULL OR v.status = %(status)s)
          AND (%(criado_por)s::bigint IS NULL OR v.criado_por = %(criado_por)s)
        ORDER BY v.concluida_em DESC, v.id DESC
        LIMIT %(limite)s
        """,
        {"inicio": inicio, "fim": fim, "sessao": sessao_id, "status": status, "limite": limite, "criado_por": criado_por},
    ).fetchall()


def resumo_por_meio(conn, sessao_id: int) -> list[dict]:
    """Vendas concluídas da sessão agrupadas por meio de pagamento (Pix e cartão ficam fora da gaveta)."""
    return conn.execute(
        """
        SELECT pg.meio, count(*) AS vendas, SUM(v.total) AS total
        FROM venda v JOIN pagamento pg ON pg.venda_id = v.id
        WHERE v.sessao_id = %s AND v.status = 'concluida'
        GROUP BY pg.meio ORDER BY pg.meio
        """,
        (sessao_id,),
    ).fetchall()


def buscar_produtos(conn, busca: str, local_id: int, limite: int = 20) -> list[dict]:
    """PDV: produtos ativos com o saldo disponível. Texto busca por trecho no nome; código e código de
    barras só casam por inteiro e, então, vêm primeiro."""
    from kaxa.validacao import termo_busca

    busca = (busca or "").strip()
    return conn.execute(
        """
        SELECT p.id, p.codigo, p.codigo_barras, p.nome, p.preco_venda, COALESCE(s.quantidade, 0) AS saldo
        FROM produto p
        LEFT JOIN estoque_saldo s ON s.produto_id = p.id AND s.local_id = %(local)s
        WHERE p.ativo
          AND (p.nome ILIKE %(padrao)s OR p.codigo = %(exato)s OR p.codigo_barras = %(exato)s)
        ORDER BY (p.codigo_barras = %(exato)s OR p.codigo = %(exato)s) DESC, lower(p.nome), p.id
        LIMIT %(limite)s
        """,
        {"local": local_id, "padrao": f"%{termo_busca(busca)}%", "exato": busca, "limite": limite},
    ).fetchall()
