"""Títulos financeiros (contas a pagar e a receber).

Por enquanto só existem as operações internas que compra e venda usam: criar, quitar, cancelar e
estornar o título na transação do chamador. As funções públicas (painel, quitação manual, lançamento
avulso, fluxo realizado) entram na etapa 10, neste mesmo módulo.

Dependência em um sentido só: compras e vendas chamam este serviço; ele não importa nenhum dos dois.
"""
from kaxa import relogio
from kaxa.erros import RegraDeNegocio
from kaxa.repositories import financeiro as repo

CATEGORIA_COMPRA = "Compra de mercadorias"


def criar_titulo_na_transacao(
    conn, ator_id: int, tipo: str, categoria: str, descricao: str, valor, vencimento,
    compra_id: int | None = None, fornecedor_id: int | None = None, cliente_id: int | None = None, em=None,
    venda_id: int | None = None,
) -> dict:
    """Cria o título aberto na transação do chamador, que já autorizou a própria função.
    `categoria` é o nome de uma categoria financeira ativa do mesmo `tipo`."""
    cat = repo.categoria_por_nome(conn, categoria, tipo)
    if cat is None:
        raise RegraDeNegocio(f"Categoria financeira '{categoria}' não encontrada.")
    return repo.criar_titulo(conn, {
        "tipo": tipo, "categoria_financeira_id": cat["id"], "descricao": descricao, "valor": valor,
        "vencimento": vencimento, "compra_id": compra_id, "venda_id": venda_id, "fornecedor_id": fornecedor_id,
        "cliente_id": cliente_id, "criado_por": ator_id, "criado_em": em or relogio.agora(),
    })


def quitar_na_transacao(conn, ator_id: int, titulo: dict, em=None, observacao: str | None = None) -> dict:
    """Quita o título aberto por inteiro: grava a baixa com o valor do título e o marca como liquidado.
    O chamador já travou o título (`FOR UPDATE`) e autorizou a própria função."""
    if titulo["status"] != "aberto":
        raise RegraDeNegocio(f"O título está {titulo['status']} e não pode ser quitado.")
    em = em or relogio.agora()
    repo.inserir_baixa(conn, {
        "titulo_id": titulo["id"], "tipo": "baixa", "valor": titulo["valor"], "ocorrido_em": em,
        "observacao": observacao, "registrado_por": ator_id, "registrado_em": em,
    })
    return repo.definir_status_titulo(conn, titulo["id"], "liquidado", em)


def cancelar_na_transacao(conn, titulo: dict, em=None) -> dict:
    """Título ainda aberto (nada foi pago) passa a cancelado."""
    if titulo["status"] != "aberto":
        raise RegraDeNegocio(f"O título está {titulo['status']} e não pode ser cancelado.")
    return repo.definir_status_titulo(conn, titulo["id"], "cancelado", em or relogio.agora())


def estornar_na_transacao(
    conn, ator_id: int, titulo: dict, em=None, venda_cancelamento_id: int | None = None, observacao: str | None = None,
) -> dict:
    """Estorno do título liquidado: copia o valor da baixa original (ninguém o digita) e marca `estornado`."""
    if titulo["status"] != "liquidado":
        raise RegraDeNegocio(f"O título está {titulo['status']} e não pode ser estornado.")
    baixa = repo.baixa_do_titulo(conn, titulo["id"], "baixa")
    if baixa is None:
        raise RegraDeNegocio("O título não tem baixa para estornar.")
    em = em or relogio.agora()
    repo.inserir_baixa(conn, {
        "titulo_id": titulo["id"], "tipo": "estorno", "valor": baixa["valor"], "ocorrido_em": em,
        "venda_cancelamento_id": venda_cancelamento_id, "observacao": observacao,
        "registrado_por": ator_id, "registrado_em": em,
    })
    return repo.definir_status_titulo(conn, titulo["id"], "estornado", em)
