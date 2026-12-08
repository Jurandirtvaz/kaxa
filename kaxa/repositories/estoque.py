"""SQL de estoque (local, saldo, movimento e inventário). Toda função recebe a conexão da transação chamadora."""
from psycopg import sql

from kaxa.validacao import termo_busca


def local_padrao(conn) -> dict:
    """O escopo prevê um único local de estoque: o primeiro ativo."""
    return conn.execute("SELECT * FROM local_estoque WHERE ativo ORDER BY id LIMIT 1").fetchone()


def local_por_id(conn, local_id: int) -> dict | None:
    return conn.execute("SELECT * FROM local_estoque WHERE id = %s", (local_id,)).fetchone()


def saldo(conn, produto_id: int, local_id: int) -> int:
    linha = conn.execute(
        "SELECT quantidade FROM estoque_saldo WHERE produto_id = %s AND local_id = %s", (produto_id, local_id)
    ).fetchone()
    return linha["quantidade"] if linha else 0


def somar(conn, produto_id: int, local_id: int, quantidade: int, em) -> int:
    """Entrada: cria a linha de saldo se não existir e soma. Devolve o saldo novo."""
    return conn.execute(
        """
        INSERT INTO estoque_saldo (produto_id, local_id, quantidade, atualizado_em)
        VALUES (%(p)s, %(l)s, %(q)s, %(em)s)
        ON CONFLICT (produto_id, local_id)
        DO UPDATE SET quantidade = estoque_saldo.quantidade + EXCLUDED.quantidade,
                      atualizado_em = EXCLUDED.atualizado_em
        RETURNING quantidade
        """,
        {"p": produto_id, "l": local_id, "q": quantidade, "em": em},
    ).fetchone()["quantidade"]


def subtrair(conn, produto_id: int, local_id: int, quantidade: int, em) -> int | None:
    """Saída atômica: só debita se o saldo cobre a quantidade. Devolve o saldo novo ou None (insuficiente).

    A condição no WHERE é reavaliada depois que uma transação concorrente solta a trava da linha,
    então duas saídas simultâneas nunca levam o saldo abaixo de zero."""
    linha = conn.execute(
        """
        UPDATE estoque_saldo
        SET quantidade = quantidade - %(q)s, atualizado_em = %(em)s
        WHERE produto_id = %(p)s AND local_id = %(l)s AND quantidade >= %(q)s
        RETURNING quantidade
        """,
        {"p": produto_id, "l": local_id, "q": quantidade, "em": em},
    ).fetchone()
    return linha["quantidade"] if linha else None


ORIGENS = ("compra_id", "venda_id", "venda_cancelamento_id", "inventario_id")
_COLUNAS_MOVIMENTO = ("produto_id", "local_id", "tipo", "quantidade", "saldo_apos", "motivo", "criado_por", "criado_em")


def inserir_movimento(conn, dados: dict) -> dict:
    """`dados` traz as colunas comuns e exatamente uma coluna de origem (uma de ORIGENS)."""
    origem = [c for c in ORIGENS if dados.get(c) is not None]
    colunas = [*_COLUNAS_MOVIMENTO, *origem]
    consulta = sql.SQL("INSERT INTO estoque_movimento ({}) VALUES ({}) RETURNING *").format(
        sql.SQL(", ").join(map(sql.Identifier, colunas)),
        sql.SQL(", ").join(sql.Placeholder() * len(colunas)),
    )
    return conn.execute(consulta, tuple(dados[c] for c in colunas)).fetchone()


def listar_saldos(conn, local_id: int, busca: str = "", incluir_inativos: bool = False, somente_abaixo_minimo: bool = False) -> list[dict]:
    """Um produto por linha, com saldo 0 para quem nunca teve movimento. Texto busca por trecho no nome;
    código e código de barras só casam por inteiro."""
    return conn.execute(
        """
        SELECT p.id, p.codigo, p.codigo_barras, p.nome, p.ativo, p.estoque_minimo,
               c.nome AS categoria_nome,
               COALESCE(s.quantidade, 0) AS quantidade,
               COALESCE(s.quantidade, 0) < p.estoque_minimo AS abaixo_minimo,
               s.atualizado_em
        FROM produto p
        JOIN categoria c ON c.id = p.categoria_id
        LEFT JOIN estoque_saldo s ON s.produto_id = p.id AND s.local_id = %(local)s
        WHERE (%(todos)s OR p.ativo)
          AND (p.nome ILIKE %(padrao)s OR p.codigo = %(exato)s OR p.codigo_barras = %(exato)s)
          AND (NOT %(abaixo)s OR COALESCE(s.quantidade, 0) < p.estoque_minimo)
        ORDER BY lower(p.nome), p.id
        """,
        {
            "local": local_id,
            "todos": incluir_inativos,
            "padrao": f"%{termo_busca(busca)}%",
            "exato": (busca or "").strip(),
            "abaixo": somente_abaixo_minimo,
        },
    ).fetchall()


def listar_movimentos(conn, produto_id: int | None = None, limite: int = 200) -> list[dict]:
    """Do mais recente para o mais antigo. `m.*` traz as colunas de origem que existirem
    (inventario_id agora; compra_id, venda_id e venda_cancelamento_id nas migrações seguintes)."""
    return conn.execute(
        """
        SELECT m.*, p.codigo AS produto_codigo, p.nome AS produto_nome,
               l.nome AS local_nome, u.nome AS responsavel
        FROM estoque_movimento m
        JOIN produto p        ON p.id = m.produto_id
        JOIN local_estoque l  ON l.id = m.local_id
        JOIN usuario u        ON u.id = m.criado_por
        WHERE (%(produto)s::bigint IS NULL OR m.produto_id = %(produto)s)
        ORDER BY m.criado_em DESC, m.id DESC
        LIMIT %(limite)s
        """,
        {"produto": produto_id, "limite": limite},
    ).fetchall()


def criar_inventario(conn, local_id: int, motivo: str, criado_por: int, em) -> dict:
    return conn.execute(
        "INSERT INTO inventario (local_id, motivo, criado_por, criado_em) VALUES (%s, %s, %s, %s) RETURNING *",
        (local_id, motivo, criado_por, em),
    ).fetchone()


def produtos_existentes(conn, produto_ids: list[int]) -> set[int]:
    linhas = conn.execute("SELECT id FROM produto WHERE id = ANY(%s)", (produto_ids,)).fetchall()
    return {linha["id"] for linha in linhas}


def travar_saldos(conn, produto_ids: list[int], local_id: int) -> dict[int, int]:
    """Garante a linha de saldo (zero) de cada produto e a trava com FOR UPDATE, em ordem crescente de
    produto_id (a ordem de travas do MER, que evita deadlock). Devolve {produto_id: saldo}."""
    ordenados = sorted(set(produto_ids))
    conn.execute(
        """
        INSERT INTO estoque_saldo (produto_id, local_id, quantidade)
        SELECT id, %s, 0 FROM unnest(%s::bigint[]) AS id ORDER BY id
        ON CONFLICT (produto_id, local_id) DO NOTHING
        """,
        (local_id, ordenados),
    )
    linhas = conn.execute(
        """
        SELECT produto_id, quantidade FROM estoque_saldo
        WHERE local_id = %s AND produto_id = ANY(%s)
        ORDER BY produto_id FOR UPDATE
        """,
        (local_id, ordenados),
    ).fetchall()
    return {linha["produto_id"]: linha["quantidade"] for linha in linhas}


def inserir_item_inventario(conn, inventario_id: int, produto_id: int, saldo_sistema: int, quantidade_contada: int) -> dict:
    return conn.execute(
        """
        INSERT INTO inventario_item (inventario_id, produto_id, saldo_sistema, quantidade_contada)
        VALUES (%s, %s, %s, %s) RETURNING *
        """,
        (inventario_id, produto_id, saldo_sistema, quantidade_contada),
    ).fetchone()
