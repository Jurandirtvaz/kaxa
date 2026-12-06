"""SQL de fornecedor e cliente, que têm a mesma estrutura. O nome da tabela vem de uma lista fixa."""
from psycopg import sql

from kaxa.validacao import termo_busca

TABELAS = ("fornecedor", "cliente")
_CAMPOS = ("nome", "documento", "telefone", "email")


def _tabela(tabela: str) -> sql.Identifier:
    if tabela not in TABELAS:
        raise ValueError(f"Tabela inválida: {tabela}")
    return sql.Identifier(tabela)


def criar(conn, tabela: str, dados: dict) -> dict:
    consulta = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING *").format(
        _tabela(tabela),
        sql.SQL(", ").join(map(sql.Identifier, _CAMPOS)),
        sql.SQL(", ").join(sql.Placeholder() * len(_CAMPOS)),
    )
    return conn.execute(consulta, tuple(dados[c] for c in _CAMPOS)).fetchone()


def atualizar(conn, tabela: str, parceiro_id: int, dados: dict) -> dict | None:
    consulta = sql.SQL("UPDATE {} SET {} WHERE id = %s RETURNING *").format(
        _tabela(tabela),
        sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(c)) for c in _CAMPOS),
    )
    return conn.execute(consulta, (*(dados[c] for c in _CAMPOS), parceiro_id)).fetchone()


def definir_ativo(conn, tabela: str, parceiro_id: int, ativo: bool) -> dict | None:
    consulta = sql.SQL("UPDATE {} SET ativo = %s WHERE id = %s RETURNING *").format(_tabela(tabela))
    return conn.execute(consulta, (ativo, parceiro_id)).fetchone()


def remover(conn, tabela: str, parceiro_id: int) -> int:
    return conn.execute(sql.SQL("DELETE FROM {} WHERE id = %s").format(_tabela(tabela)), (parceiro_id,)).rowcount


def por_id(conn, tabela: str, parceiro_id: int) -> dict | None:
    return conn.execute(sql.SQL("SELECT * FROM {} WHERE id = %s").format(_tabela(tabela)), (parceiro_id,)).fetchone()


def listar(conn, tabela: str, busca: str = "", incluir_inativos: bool = True) -> list[dict]:
    padrao = f"%{termo_busca(busca)}%"
    consulta = sql.SQL(
        """
        SELECT * FROM {}
        WHERE (%s OR ativo) AND (nome ILIKE %s OR coalesce(documento, '') ILIKE %s)
        ORDER BY lower(nome), id
        """
    ).format(_tabela(tabela))
    return conn.execute(consulta, (incluir_inativos, padrao, padrao)).fetchall()


def buscar_para_venda(conn, tabela: str, busca: str, limite: int = 20) -> list[dict]:
    consulta = sql.SQL(
        """
        SELECT id, nome, documento FROM {}
        WHERE ativo AND (nome ILIKE %s OR coalesce(documento, '') ILIKE %s)
        ORDER BY lower(nome), id LIMIT %s
        """
    ).format(_tabela(tabela))
    return conn.execute(consulta, (f"%{termo_busca(busca.strip())}%",) * 2 + (limite,)).fetchall()
