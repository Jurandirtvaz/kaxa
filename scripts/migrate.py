"""Aplica migrações SQL pendentes, em ordem alfabética.

Uso: python scripts/migrate.py
"""
import tomllib
from pathlib import Path

import psycopg

RAIZ = Path(__file__).resolve().parent.parent
PASTA_MIGRACOES = RAIZ / "migrations"

def url_banco() -> str:
     # Lê o mesmo secrets.toml do Streamlit, sem precisar subir o app
    with open(RAIZ / ".streamlit" / "secrets.toml", "rb") as f:
        return tomllib.load(f)["database"]["url"]

def main() -> None:
    with psycopg.connect(url_banco(), autocommit=True, prepare_threshold=None) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                versao      text PRIMARY KEY,
                aplicada_em timestamptz NOT NULL DEFAULT now()
            )
        """)
        aplicadas = {linha[0] for linha in conn.execute("SELECT versao FROM schema_migrations")}

        pendentes = [a for a in sorted(PASTA_MIGRACOES.glob("*.sql")) if a.name not in aplicadas]
        for arquivo in pendentes:
            print(f"Aplicando {arquivo.name}...")
            # Cada arquivo roda em sua própria transação: ou aplica inteiro, ou nada
            with conn.transaction():
                conn.execute(arquivo.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_migrations (versao) VALUES (%s)", (arquivo.name,))

        print(f"{len(pendentes)} migração(ões) aplicada(s). Banco atualizado.")


if __name__ == "__main__":
    main()