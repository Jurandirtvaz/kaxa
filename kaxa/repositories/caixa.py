"""SQL de terminal, sessão de caixa e movimentos da gaveta. Toda função recebe a conexão da transação chamadora."""
from psycopg import sql

# Colunas de origem que o movimento pode ter. `venda_id` e `venda_cancelamento_id` só existem depois da
# migração 009: enquanto isso, nenhum movimento as informa.
ORIGENS = ("venda_id", "venda_cancelamento_id")
_COLUNAS_MOVIMENTO = ("sessao_id", "tipo", "valor", "motivo", "criado_por", "criado_em")

_ESPERADO = "COALESCE((SELECT SUM(m.valor) FROM caixa_movimento m WHERE m.sessao_id = s.id), 0)"
_SESSAO_COM_NOMES = f"""
    SELECT s.*, t.nome AS terminal_nome, ua.nome AS aberta_por_nome, uf.nome AS fechada_por_nome,
           {_ESPERADO} AS esperado_atual
    FROM caixa_sessao s
    JOIN terminal t ON t.id = s.terminal_id
    JOIN usuario ua ON ua.id = s.aberta_por
    LEFT JOIN usuario uf ON uf.id = s.fechada_por
"""


def terminal_padrao(conn) -> dict:
    """O escopo prevê um único terminal: o primeiro ativo."""
    return conn.execute("SELECT * FROM terminal WHERE ativo ORDER BY id LIMIT 1").fetchone()


def criar_sessao(conn, terminal_id: int, fundo_inicial, aberta_por: int, em) -> dict:
    return conn.execute(
        """
        INSERT INTO caixa_sessao (terminal_id, fundo_inicial, aberta_por, aberta_em)
        VALUES (%s, %s, %s, %s) RETURNING *
        """,
        (terminal_id, fundo_inicial, aberta_por, em),
    ).fetchone()


def travar_sessao(conn, sessao_id: int) -> dict | None:
    """Trava a sessão até o fim da transação: quem chegar depois (outro movimento, o fechamento) espera e lê o status já atualizado."""
    return conn.execute("SELECT * FROM caixa_sessao WHERE id = %s FOR UPDATE", (sessao_id,)).fetchone()


def aberta_do_terminal(conn, terminal_id: int) -> dict | None:
    return conn.execute(
        _SESSAO_COM_NOMES + " WHERE s.terminal_id = %s AND s.status = 'aberta'", (terminal_id,)
    ).fetchone()


def com_nomes(conn, sessao_id: int) -> dict | None:
    return conn.execute(_SESSAO_COM_NOMES + " WHERE s.id = %s", (sessao_id,)).fetchone()


def listar_sessoes(conn, limite: int) -> list[dict]:
    """Da mais recente para a mais antiga. `esperado_atual` vale para aberta e fechada (para a fechada é o mesmo que `valor_esperado`)."""
    return conn.execute(_SESSAO_COM_NOMES + " ORDER BY s.aberta_em DESC, s.id DESC LIMIT %s", (limite,)).fetchall()


def inserir_movimento(conn, dados: dict) -> dict:
    """`dados` traz as colunas comuns e, no máximo, uma coluna de origem (uma de ORIGENS)."""
    origem = [c for c in ORIGENS if dados.get(c) is not None]
    colunas = [*_COLUNAS_MOVIMENTO, *origem]
    consulta = sql.SQL("INSERT INTO caixa_movimento ({}) VALUES ({}) RETURNING *").format(
        sql.SQL(", ").join(map(sql.Identifier, colunas)),
        sql.SQL(", ").join(sql.Placeholder() * len(colunas)),
    )
    return conn.execute(consulta, tuple(dados[c] for c in colunas)).fetchone()


def esperado(conn, sessao_id: int):
    """Dinheiro que deveria estar na gaveta: soma dos movimentos com sinal da sessão."""
    return conn.execute(
        "SELECT COALESCE(SUM(valor), 0) AS esperado FROM caixa_movimento WHERE sessao_id = %s", (sessao_id,)
    ).fetchone()["esperado"]


def totais_por_tipo(conn, sessao_id: int) -> dict:
    linhas = conn.execute(
        "SELECT tipo, SUM(valor) AS total FROM caixa_movimento WHERE sessao_id = %s GROUP BY tipo", (sessao_id,)
    ).fetchall()
    return {linha["tipo"]: linha["total"] for linha in linhas}


def movimentos(conn, sessao_id: int) -> list[dict]:
    """Do mais antigo ao mais recente, com o responsável."""
    return conn.execute(
        """
        SELECT m.*, u.nome AS responsavel
        FROM caixa_movimento m
        JOIN usuario u ON u.id = m.criado_por
        WHERE m.sessao_id = %s
        ORDER BY m.criado_em, m.id
        """,
        (sessao_id,),
    ).fetchall()


def marcar_fechada(conn, sessao_id: int, fechada_por: int, em, esperado, contado, diferenca) -> dict:
    return conn.execute(
        """
        UPDATE caixa_sessao
        SET status = 'fechada', fechada_por = %s, fechada_em = %s,
            valor_esperado = %s, valor_contado = %s, diferenca = %s
        WHERE id = %s RETURNING *
        """,
        (fechada_por, em, esperado, contado, diferenca, sessao_id),
    ).fetchone()
