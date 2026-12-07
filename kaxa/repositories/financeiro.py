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


# ---- consultas do módulo financeiro (etapa 10)

_TITULO = """
    SELECT t.*, cf.nome AS categoria_nome,
           f.nome AS fornecedor_nome, c.nome AS cliente_nome,
           (t.status = 'aberto' AND t.vencimento < %(hoje)s) AS vencido,
           CASE WHEN t.compra_id IS NOT NULL THEN 'compra'
                WHEN t.venda_id  IS NOT NULL THEN 'venda'
                ELSE 'avulso' END AS origem
    FROM titulo t
    JOIN categoria_financeira cf ON cf.id = t.categoria_financeira_id
    LEFT JOIN fornecedor f ON f.id = t.fornecedor_id
    LEFT JOIN cliente    c ON c.id = t.cliente_id
"""


def titulo_com_nomes(conn, titulo_id: int, hoje) -> dict | None:
    return conn.execute(_TITULO + " WHERE t.id = %(id)s", {"hoje": hoje, "id": titulo_id}).fetchone()


def travar_titulo(conn, titulo_id: int) -> dict | None:
    return conn.execute("SELECT * FROM titulo WHERE id = %s FOR UPDATE", (titulo_id,)).fetchone()


def listar_titulos(conn, hoje, tipo, status, fornecedor_id, cliente_id, so_vencidos, limite: int) -> list[dict]:
    return conn.execute(
        _TITULO + """
        WHERE (%(tipo)s::text IS NULL OR t.tipo = %(tipo)s)
          AND (%(status)s::text IS NULL OR t.status = %(status)s)
          AND (%(fornecedor)s::bigint IS NULL OR t.fornecedor_id = %(fornecedor)s)
          AND (%(cliente)s::bigint IS NULL OR t.cliente_id = %(cliente)s)
          AND (NOT %(vencidos)s OR (t.status = 'aberto' AND t.vencimento < %(hoje)s))
        ORDER BY (t.status = 'aberto') DESC, t.vencimento, t.id
        LIMIT %(limite)s
        """,
        {"hoje": hoje, "tipo": tipo, "status": status, "fornecedor": fornecedor_id, "cliente": cliente_id,
         "vencidos": so_vencidos, "limite": limite},
    ).fetchall()


def baixas_do_titulo(conn, titulo_id: int) -> list[dict]:
    return conn.execute(
        """
        SELECT b.*, u.nome AS registrado_por_nome
        FROM titulo_baixa b JOIN usuario u ON u.id = b.registrado_por
        WHERE b.titulo_id = %s ORDER BY b.ocorrido_em, b.id
        """,
        (titulo_id,),
    ).fetchall()


def totais_abertos(conn, hoje) -> list[dict]:
    """Por tipo: quanto há em aberto e quanto já venceu."""
    return conn.execute(
        """
        SELECT tipo, count(*) AS qtd, COALESCE(SUM(valor), 0) AS total,
               count(*) FILTER (WHERE vencimento < %(hoje)s) AS qtd_vencidos,
               COALESCE(SUM(valor) FILTER (WHERE vencimento < %(hoje)s), 0) AS vencido
        FROM titulo WHERE status = 'aberto' GROUP BY tipo
        """,
        {"hoje": hoje},
    ).fetchall()


def abertos_por_parceiro(conn, hoje, tipo: str) -> list[dict]:
    """Títulos abertos agrupados por fornecedor (pagar) ou cliente (receber); sem parceiro vira 'Sem vínculo'."""
    coluna, tabela = ("fornecedor_id", "fornecedor") if tipo == "pagar" else ("cliente_id", "cliente")
    return conn.execute(
        f"""
        SELECT t.{coluna} AS parceiro_id, COALESCE(p.nome, 'Sem vínculo') AS nome,
               count(*) AS qtd, SUM(t.valor) AS total,
               COALESCE(SUM(t.valor) FILTER (WHERE t.vencimento < %(hoje)s), 0) AS vencido,
               min(t.vencimento) AS proximo_vencimento
        FROM titulo t LEFT JOIN {tabela} p ON p.id = t.{coluna}
        WHERE t.status = 'aberto' AND t.tipo = %(tipo)s
        GROUP BY t.{coluna}, p.nome
        ORDER BY vencido DESC, total DESC, nome
        """,
        {"hoje": hoje, "tipo": tipo},
    ).fetchall()


def pedidos_abertos(conn) -> dict:
    """Compras pedidas e ainda não recebidas: não são dívida, não geram título."""
    return conn.execute(
        """
        SELECT count(DISTINCT c.id) AS qtd, COALESCE(SUM(ci.quantidade * ci.custo_unitario), 0) AS valor
        FROM compra c LEFT JOIN compra_item ci ON ci.compra_id = c.id WHERE c.status = 'aberta'
        """
    ).fetchone()


def fluxo_realizado(conn, ini, fim) -> list[dict]:
    """Eventos financeiros no período, com sinal: entrada positiva, saída negativa.
    Baixa de receber entra, baixa de pagar sai; o estorno inverte o sinal. Data = momento da baixa."""
    return conn.execute(
        """
        SELECT b.id AS baixa_id, b.titulo_id, b.tipo AS evento, b.ocorrido_em, b.valor, b.observacao,
               t.tipo, t.descricao, t.compra_id, t.venda_id, b.venda_cancelamento_id,
               cf.nome AS categoria_nome,
               COALESCE(f.nome, c.nome) AS parceiro_nome,
               CASE WHEN t.compra_id IS NOT NULL THEN 'compra'
                    WHEN t.venda_id  IS NOT NULL THEN 'venda'
                    ELSE 'avulso' END AS origem,
               CASE WHEN (t.tipo = 'receber') = (b.tipo = 'baixa') THEN b.valor ELSE -b.valor END AS valor_assinado
        FROM titulo_baixa b
        JOIN titulo t ON t.id = b.titulo_id
        JOIN categoria_financeira cf ON cf.id = t.categoria_financeira_id
        LEFT JOIN fornecedor f ON f.id = t.fornecedor_id
        LEFT JOIN cliente    c ON c.id = t.cliente_id
        WHERE (%(ini)s::timestamptz IS NULL OR b.ocorrido_em >= %(ini)s)
          AND (%(fim)s::timestamptz IS NULL OR b.ocorrido_em < %(fim)s)
        ORDER BY b.ocorrido_em DESC, b.id DESC
        """,
        {"ini": ini, "fim": fim},
    ).fetchall()


# ---- categorias financeiras

def listar_categorias(conn, tipo: str | None, incluir_inativas: bool) -> list[dict]:
    return conn.execute(
        """
        SELECT * FROM categoria_financeira
        WHERE (%(tipo)s::text IS NULL OR tipo = %(tipo)s) AND (%(todas)s OR ativo)
        ORDER BY tipo, lower(nome)
        """,
        {"tipo": tipo, "todas": incluir_inativas},
    ).fetchall()


def categoria_por_id(conn, categoria_id: int) -> dict | None:
    return conn.execute("SELECT * FROM categoria_financeira WHERE id = %s", (categoria_id,)).fetchone()


def criar_categoria(conn, nome: str, tipo: str) -> dict:
    return conn.execute(
        "INSERT INTO categoria_financeira (nome, tipo) VALUES (%s, %s) RETURNING *", (nome, tipo)
    ).fetchone()


def definir_categoria_ativa(conn, categoria_id: int, ativo: bool) -> dict:
    return conn.execute(
        "UPDATE categoria_financeira SET ativo = %s WHERE id = %s RETURNING *", (ativo, categoria_id)
    ).fetchone()
