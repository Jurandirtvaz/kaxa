"""Compras ao fornecedor (só gestor): pedido aberto, itens com custo, recebimento e cancelamento.

Compra aberta é só um pedido, sempre com ao menos um item: não mexe em estoque nem gera conta a pagar. O recebimento integral
grava, numa única transação, as entradas de estoque, o título a pagar e o custo atual dos produtos.
Não há estorno de recebimento (limitação aceita do escopo).
"""
from kaxa import db, permissoes, relogio, validacao
from kaxa.erros import RegraDeNegocio
from kaxa.permissoes import Funcao
from kaxa.repositories import compras as repo
from kaxa.repositories import financeiro as repo_financeiro
from kaxa.repositories import parceiros as repo_parceiros
from kaxa.repositories import produtos as repo_produtos
from kaxa.services import estoque, financeiro

STATUS = ("aberta", "recebida", "cancelada")


def _fornecedor_ativo(conn, fornecedor_id: int) -> dict:
    fornecedor = repo_parceiros.por_id(conn, "fornecedor", fornecedor_id)
    if fornecedor is None:
        raise RegraDeNegocio("Fornecedor não encontrado.")
    if not fornecedor["ativo"]:
        raise RegraDeNegocio("O fornecedor está inativo. Escolha outro ou reative-o.")
    return fornecedor


def _cabecalho(vencimento, observacao) -> tuple:
    venc = validacao.data(vencimento, "o vencimento")
    if venc < relogio.hoje():
        raise RegraDeNegocio("O vencimento não pode ser anterior a hoje.")
    return venc, validacao.texto_opcional(observacao, "a observação", 300)


def _compra_aberta(conn, compra_id: int) -> dict:
    """Trava a compra e exige que ainda esteja aberta (só então ela pode ser editada)."""
    compra = repo.travar(conn, compra_id)
    if compra is None:
        raise RegraDeNegocio("Compra não encontrada.")
    if compra["status"] != "aberta":
        raise RegraDeNegocio(f"A compra está {compra['status']} e não pode mais ser alterada.")
    return compra


def _item_validado(conn, produto_id: int, quantidade, custo_unitario) -> tuple:
    """Valida o item e devolve (produto_id, quantidade, custo). Sem custo informado vale o custo atual do
    produto; se ele não tiver custo, é preciso informar."""
    qtd = validacao.inteiro_positivo(quantidade, "a quantidade")
    produto = repo_produtos.por_id(conn, produto_id)
    if produto is None:
        raise RegraDeNegocio("Produto não encontrado.")
    if not produto["ativo"]:
        raise RegraDeNegocio("O produto está inativo. Reative-o para comprá-lo.")
    if custo_unitario is None or not str(custo_unitario).strip():
        if produto["custo"] is None:
            raise RegraDeNegocio(f"Informe o custo de {produto['nome']}: o produto não tem custo cadastrado.")
        custo = produto["custo"]
    else:
        custo = validacao.dinheiro(custo_unitario, "o custo", permitir_zero=True)
    return produto_id, qtd, custo


# ---- pedido (compra aberta)

def criar(ator_id: int, fornecedor_id: int, vencimento, observacao=None, itens=()) -> dict:
    """Abre a compra (pedido ao fornecedor) já com os itens `[(produto_id, quantidade, custo_unitario)]`.

    Cabeçalho e itens são gravados numa única transação: qualquer item inválido desfaz tudo. Sem itens
    a compra não abre. Produto repetido na lista vale uma vez só, com a última quantidade e o último custo."""
    venc, obs = _cabecalho(vencimento, observacao)
    itens = list(itens or ())
    if not itens:
        raise RegraDeNegocio("Adicione ao menos um item à compra.")
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.COMPRAS)
        _fornecedor_ativo(conn, fornecedor_id)
        validados = {}
        for produto_id, quantidade, custo in itens:
            item = _item_validado(conn, produto_id, quantidade, custo)
            validados[item[0]] = item
        compra = repo.criar(conn, fornecedor_id, venc, obs, ator_id, relogio.agora())
        for produto_id, qtd, custo in validados.values():
            repo.salvar_item(conn, compra["id"], produto_id, qtd, custo)
        return compra


def atualizar(ator_id: int, compra_id: int, fornecedor_id: int, vencimento, observacao=None) -> dict:
    venc, obs = _cabecalho(vencimento, observacao)
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.COMPRAS)
        atual = _compra_aberta(conn, compra_id)
        if fornecedor_id != atual["fornecedor_id"]:
            _fornecedor_ativo(conn, fornecedor_id)
        return repo.atualizar_cabecalho(conn, compra_id, fornecedor_id, venc, obs, relogio.agora())


def salvar_item(ator_id: int, compra_id: int, produto_id: int, quantidade, custo_unitario=None) -> dict:
    """Inclui o produto ou, se já estiver na compra, troca quantidade e custo."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.COMPRAS)
        _compra_aberta(conn, compra_id)
        return repo.salvar_item(conn, compra_id, *_item_validado(conn, produto_id, quantidade, custo_unitario))


def remover_item(ator_id: int, compra_id: int, produto_id: int) -> None:
    """Tira o produto da compra. A compra aberta nunca fica sem itens: para desistir dela, cancele-a."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.COMPRAS)
        _compra_aberta(conn, compra_id)
        itens = repo.itens(conn, compra_id)
        if not any(i["produto_id"] == produto_id for i in itens):
            raise RegraDeNegocio("O produto não está na compra.")
        if len(itens) == 1:
            raise RegraDeNegocio("Uma compra aberta não pode ficar sem itens. Adicione outro item antes ou cancele o pedido.")
        repo.remover_item(conn, compra_id, produto_id)


def cancelar(ator_id: int, compra_id: int) -> dict:
    """Cancela a compra aberta. Não há efeito a desfazer: pedido aberto não moveu estoque nem gerou título."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.COMPRAS)
        _compra_aberta(conn, compra_id)
        return repo.marcar_cancelada(conn, compra_id, relogio.agora())


# ---- recebimento

def receber(ator_id: int, compra_id: int) -> dict:
    """Confirma o recebimento integral: entradas de estoque, título a pagar e custo atual dos produtos.

    Tudo ou nada, numa transação. Repetir a confirmação é seguro: a compra é travada com FOR UPDATE e,
    se já estiver recebida, a chamada devolve a compra sem repetir nenhum efeito.
    """
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.COMPRAS)
        compra = repo.travar(conn, compra_id)
        if compra is None:
            raise RegraDeNegocio("Compra não encontrada.")
        if compra["status"] == "recebida":
            return compra
        if compra["status"] == "cancelada":
            raise RegraDeNegocio("A compra está cancelada e não pode ser recebida.")
        fornecedor = _fornecedor_ativo(conn, compra["fornecedor_id"])
        itens = repo.itens(conn, compra_id)
        if not itens:
            raise RegraDeNegocio("A compra não tem itens.")
        total = sum(item["quantidade"] * item["custo_unitario"] for item in itens)
        if total <= 0:
            raise RegraDeNegocio("O total da compra deve ser maior que zero.")
        em = relogio.agora()

        financeiro.criar_titulo_na_transacao(
            conn, ator_id, "pagar", financeiro.CATEGORIA_COMPRA, f"Compra #{compra_id} - {fornecedor['nome']}",
            total, compra["vencimento"], compra_id=compra_id, fornecedor_id=compra["fornecedor_id"], em=em,
        )
        estoque.registrar_movimentos_na_transacao(
            conn, ator_id, "entrada_compra", [(i["produto_id"], i["quantidade"]) for i in itens], compra_id, em=em,
        )
        for item in itens:  # o custo atual do produto passa a ser o da última compra recebida
            repo_produtos.definir_custo(conn, item["produto_id"], item["custo_unitario"])
        return repo.marcar_recebida(conn, compra_id, total, ator_id, em)


# ---- consultas

def obter(ator_id: int, compra_id: int) -> dict:
    """A compra com fornecedor, itens e, depois do recebimento, a pendência (título) gerada."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.COMPRAS)
        compra = repo.com_fornecedor(conn, compra_id)
        if compra is None:
            raise RegraDeNegocio("Compra não encontrada.")
        compra["itens"] = repo.itens(conn, compra_id)
        compra["valor"] = compra["total"] if compra["total"] is not None else compra["valor_itens"]
        compra["titulo"] = repo_financeiro.titulo_da_compra(conn, compra_id)
        return compra


def listar(ator_id: int, fornecedor_id: int | None = None, status: str | None = None, limite: int = 200) -> list[dict]:
    if status is not None and status not in STATUS:
        raise RegraDeNegocio("Situação de compra inválida.")
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.COMPRAS)
        return repo.listar(conn, fornecedor_id, status, limite)


def resumo_por_fornecedor(ator_id: int) -> list[dict]:
    """Quanto há com cada fornecedor: pedido em aberto (não recebido), a pagar (recebido e não quitado,
    com o vencido destacado) e total já comprado."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.COMPRAS)
        return repo.resumo_por_fornecedor(conn, relogio.hoje())
