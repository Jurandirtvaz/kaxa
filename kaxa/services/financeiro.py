"""Títulos financeiros (contas a pagar e a receber).

Nesta etapa só existe o que o recebimento de compra precisa: criar o título. Quitação, estorno,
painel e fluxo realizado entram na etapa 10, neste mesmo módulo.

Dependência em um sentido só: compras e vendas chamam este serviço; ele não importa nenhum dos dois.
"""
from kaxa import relogio
from kaxa.erros import RegraDeNegocio
from kaxa.repositories import financeiro as repo

CATEGORIA_COMPRA = "Compra de mercadorias"


def criar_titulo_na_transacao(
    conn, ator_id: int, tipo: str, categoria: str, descricao: str, valor, vencimento,
    compra_id: int | None = None, fornecedor_id: int | None = None, cliente_id: int | None = None, em=None,
) -> dict:
    """Cria o título aberto na transação do chamador, que já autorizou a própria função.
    `categoria` é o nome de uma categoria financeira ativa do mesmo `tipo`."""
    cat = repo.categoria_por_nome(conn, categoria, tipo)
    if cat is None:
        raise RegraDeNegocio(f"Categoria financeira '{categoria}' não encontrada.")
    return repo.criar_titulo(conn, {
        "tipo": tipo, "categoria_financeira_id": cat["id"], "descricao": descricao, "valor": valor,
        "vencimento": vencimento, "compra_id": compra_id, "fornecedor_id": fornecedor_id,
        "cliente_id": cliente_id, "criado_por": ator_id, "criado_em": em or relogio.agora(),
    })
