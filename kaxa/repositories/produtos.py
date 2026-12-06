"""SQL da tabela produto. Toda função recebe a conexão da transação chamadora."""
from kaxa.validacao import termo_busca

# codigo não entra: é gerado pela sequência do banco e não muda
_COLUNAS = ("categoria_id", "codigo_barras", "nome", "preco_venda", "estoque_minimo")


def criar(conn, dados: dict) -> dict:
    return conn.execute(
        f"INSERT INTO produto ({', '.join(_COLUNAS)}) VALUES ({', '.join(['%s'] * len(_COLUNAS))}) RETURNING *",
        tuple(dados[c] for c in _COLUNAS),
    ).fetchone()


def atualizar(conn, produto_id: int, dados: dict) -> dict | None:
    sets = ", ".join(f"{c} = %s" for c in _COLUNAS)
    return conn.execute(
        f"UPDATE produto SET {sets} WHERE id = %s RETURNING *",
        (*(dados[c] for c in _COLUNAS), produto_id),
    ).fetchone()


def definir_ativo(conn, produto_id: int, ativo: bool) -> dict | None:
    return conn.execute(
        "UPDATE produto SET ativo = %s WHERE id = %s RETURNING *", (ativo, produto_id)
    ).fetchone()


def remover(conn, produto_id: int) -> int:
    return conn.execute("DELETE FROM produto WHERE id = %s", (produto_id,)).rowcount


def proximo_codigo(conn) -> int:
    """Número que a sequência vai atribuir ao próximo produto (só para exibir; a atribuição real é no INSERT)."""
    linha = conn.execute(
        "SELECT CASE WHEN is_called THEN last_value + 1 ELSE last_value END AS proximo FROM produto_codigo_seq"
    ).fetchone()
    return linha["proximo"]


def por_id(conn, produto_id: int) -> dict | None:
    return conn.execute("SELECT * FROM produto WHERE id = %s", (produto_id,)).fetchone()


def listar(conn, busca: str = "", incluir_inativos: bool = True) -> list[dict]:
    """Gestão: todos os campos, com o nome da categoria."""
    padrao = f"%{termo_busca(busca)}%"
    return conn.execute(
        """
        SELECT p.*, c.nome AS categoria_nome
        FROM produto p JOIN categoria c ON c.id = p.categoria_id
        WHERE (%s OR p.ativo)
          AND (p.nome ILIKE %s OR p.codigo ILIKE %s OR coalesce(p.codigo_barras, '') ILIKE %s)
        ORDER BY lower(p.nome), p.id
        """,
        (incluir_inativos, padrao, padrao, padrao),
    ).fetchall()


def buscar_para_venda(conn, busca: str, limite: int = 20) -> list[dict]:
    """PDV: só produtos ativos; código ou código de barras exatos vêm primeiro. Expõe só o que o balcão precisa."""
    busca = busca.strip()
    padrao = f"%{termo_busca(busca)}%"
    return conn.execute(
        """
        SELECT p.id, p.codigo, p.codigo_barras, p.nome, p.preco_venda
        FROM produto p
        WHERE p.ativo
          AND (p.nome ILIKE %(padrao)s OR p.codigo ILIKE %(padrao)s OR p.codigo_barras = %(exato)s)
        ORDER BY (p.codigo_barras = %(exato)s OR upper(p.codigo) = upper(%(exato)s)) DESC, lower(p.nome), p.id
        LIMIT %(limite)s
        """,
        {"padrao": padrao, "exato": busca, "limite": limite},
    ).fetchall()
