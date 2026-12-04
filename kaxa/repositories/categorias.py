"""SQL da tabela categoria. Toda função recebe a conexão da transação chamadora."""


def criar(conn, nome: str) -> dict:
    return conn.execute("INSERT INTO categoria (nome) VALUES (%s) RETURNING *", (nome,)).fetchone()


def atualizar(conn, categoria_id: int, nome: str) -> dict | None:
    return conn.execute(
        "UPDATE categoria SET nome = %s WHERE id = %s RETURNING *", (nome, categoria_id)
    ).fetchone()


def definir_ativo(conn, categoria_id: int, ativo: bool) -> dict | None:
    return conn.execute(
        "UPDATE categoria SET ativo = %s WHERE id = %s RETURNING *", (ativo, categoria_id)
    ).fetchone()


def remover(conn, categoria_id: int) -> int:
    return conn.execute("DELETE FROM categoria WHERE id = %s", (categoria_id,)).rowcount


def por_id(conn, categoria_id: int) -> dict | None:
    return conn.execute("SELECT * FROM categoria WHERE id = %s", (categoria_id,)).fetchone()


def listar(conn, incluir_inativas: bool = True) -> list[dict]:
    return conn.execute(
        """
        SELECT c.*, (SELECT count(*) FROM produto p WHERE p.categoria_id = c.id) AS produtos
        FROM categoria c
        WHERE %s OR c.ativo
        ORDER BY lower(c.nome)
        """,
        (incluir_inativas,),
    ).fetchall()
