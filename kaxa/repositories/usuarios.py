"""SQL da tabela usuario. Toda função recebe a conexão da transação chamadora."""


def por_id(conn, usuario_id: int) -> dict | None:
    return conn.execute("SELECT * FROM usuario WHERE id = %s", (usuario_id,)).fetchone()


def por_sub(conn, sub: str) -> dict | None:
    return conn.execute("SELECT * FROM usuario WHERE google_sub = %s", (sub,)).fetchone()


def por_email(conn, email: str) -> dict | None:
    return conn.execute("SELECT * FROM usuario WHERE email = %s", (email,)).fetchone()


def criar(conn, email: str, nome: str, perfil: str, status: str, google_sub: str | None = None) -> dict | None:
    """Insere e devolve a linha; None se o e-mail ou o sub já existir."""
    return conn.execute(
        """
        INSERT INTO usuario (email, nome, perfil, status, google_sub)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT DO NOTHING
        RETURNING *
        """,
        (email, nome, perfil, status, google_sub),
    ).fetchone()


def vincular_sub(conn, usuario_id: int, sub: str) -> dict | None:
    """Grava o sub só se ainda estiver vazio; None se outra sessão vinculou antes."""
    return conn.execute(
        "UPDATE usuario SET google_sub = %s WHERE id = %s AND google_sub IS NULL RETURNING *",
        (sub, usuario_id),
    ).fetchone()


def registrar_acesso(conn, usuario_id: int) -> None:
    """Atualiza o último acesso no máximo a cada 10 minutos, para não escrever a cada clique."""
    conn.execute(
        """
        UPDATE usuario SET ultimo_acesso_em = now()
        WHERE id = %s AND (ultimo_acesso_em IS NULL OR ultimo_acesso_em < now() - interval '10 minutes')
        """,
        (usuario_id,),
    )


def listar(conn) -> list[dict]:
    return conn.execute("SELECT * FROM usuario ORDER BY lower(nome), id").fetchall()


def atualizar_perfil(conn, usuario_id: int, perfil: str) -> None:
    conn.execute("UPDATE usuario SET perfil = %s WHERE id = %s", (perfil, usuario_id))


def atualizar_status(conn, usuario_id: int, status: str) -> None:
    conn.execute("UPDATE usuario SET status = %s WHERE id = %s", (status, usuario_id))


def travar_gestores_ativos(conn) -> list[dict]:
    """Trava os gestores ativos para que duas desativações simultâneas não zerem o grupo."""
    return conn.execute(
        "SELECT id FROM usuario WHERE perfil = 'gestor' AND status = 'ativo' ORDER BY id FOR UPDATE"
    ).fetchall()
