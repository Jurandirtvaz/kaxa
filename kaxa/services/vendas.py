"""Vendas do balcão: finalização, cancelamento pelo gestor, histórico e comprovante.

Convenção de serviços do projeto:
- função pública (`finalizar`, `cancelar`, consultas): abre a transação, chama `permissoes.exigir` e delega;
- `finalizar_na_transacao`: recebe a transação do chamador e NÃO autoriza. É a finalização única do PDV,
  reutilizada na conversão de pedido (`pedidos.converter`). Nunca é chamada por página.

Dependências em um sentido só: vendas usa estoque, financeiro e caixa; nenhum deles importa vendas.

Finalizar grava, numa única transação: venda, itens (preço e custo históricos), pagamento, saída de
estoque, movimento da gaveta (só dinheiro) e título a receber (dinheiro e Pix já liquidados; cartão
fica a receber). Qualquer falha desfaz tudo. A ordem de travas é a do MER:
sessão de caixa → pedido → título → saldo de estoque (por `produto_id`).
"""
import uuid
from datetime import datetime, time, timedelta
from decimal import Decimal

from kaxa import db, permissoes, relogio, validacao
from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.permissoes import Funcao
from kaxa.repositories import financeiro as repo_financeiro
from kaxa.repositories import parceiros as repo_parceiros
from kaxa.repositories import pedidos as repo_pedidos
from kaxa.repositories import produtos as repo_produtos
from kaxa.repositories import vendas as repo
from kaxa.services import caixa, estoque, financeiro

MEIOS = ("dinheiro", "pix", "cartao")
ROTULO_MEIO = {"dinheiro": "Dinheiro", "pix": "Pix", "cartao": "Cartão"}
CATEGORIA_VENDA = "Venda de mercadorias"
STATUS = ("concluida", "cancelada")


def nova_chave() -> uuid.UUID:
    """Chave de idempotência de um carrinho. A página gera uma por carrinho e só troca depois do sucesso."""
    return uuid.uuid4()


def _chave(valor) -> uuid.UUID:
    if isinstance(valor, uuid.UUID):
        return valor
    try:
        return uuid.UUID(str(valor))
    except (ValueError, AttributeError, TypeError):
        raise RegraDeNegocio("Chave da venda inválida.") from None


def _itens_do_carrinho(itens) -> list[dict]:
    """Junta o mesmo produto numa linha só (soma as quantidades) e valida o formato. O preço NUNCA vem
    do carrinho: o servidor lê o preço do produto."""
    juntos: dict[int, int] = {}
    for item in itens or ():
        try:
            produto_id, quantidade = item
        except (TypeError, ValueError):
            raise RegraDeNegocio("Carrinho inválido.") from None
        if isinstance(produto_id, bool) or not isinstance(produto_id, int):
            raise RegraDeNegocio("Carrinho inválido.")
        juntos[produto_id] = juntos.get(produto_id, 0) + validacao.inteiro_positivo(quantidade, "a quantidade")
    if not juntos:
        raise RegraDeNegocio("Adicione ao menos um item à venda.")
    return [{"produto_id": pid, "quantidade": qtd, "preco_unitario": None} for pid, qtd in juntos.items()]


def _linhas_validas(conn, linhas: list[dict]) -> list[dict]:
    """Confere produto ativo e define preço (do pedido, se cotado; senão o do produto) e custo do momento."""
    validas = []
    for linha in sorted(linhas, key=lambda item: item["produto_id"]):
        produto = repo_produtos.por_id(conn, linha["produto_id"])
        if produto is None:
            raise RegraDeNegocio("Produto não encontrado.")
        if not produto["ativo"]:
            raise RegraDeNegocio(f"O produto {produto['nome']} está inativo e não pode ser vendido.")
        preco = linha["preco_unitario"] if linha["preco_unitario"] is not None else produto["preco_venda"]
        validas.append({
            "produto_id": produto["id"], "quantidade": linha["quantidade"],
            "preco_unitario": preco, "custo_unitario": produto["custo"],
        })
    return validas


def _pagamento(meio, valor_recebido, referencia, total: Decimal) -> tuple:
    """Valida meio e valor recebido. Só o dinheiro leva valor recebido (e gera troco)."""
    if meio not in MEIOS:
        raise RegraDeNegocio("Escolha o meio de pagamento: dinheiro, Pix ou cartão.")
    referencia = validacao.texto_opcional(referencia, "a referência", 60)
    if meio != "dinheiro":
        return None, referencia
    if valor_recebido is None or not str(valor_recebido).strip():
        raise RegraDeNegocio("Informe o valor recebido em dinheiro.")
    recebido = validacao.dinheiro(valor_recebido, "o valor recebido")
    if recebido < total:
        raise RegraDeNegocio("O valor recebido é menor que o total da venda.")
    return recebido, referencia


def _cliente(conn, cliente_id) -> int | None:
    if cliente_id is None:
        return None
    cliente = repo_parceiros.por_id(conn, "cliente", cliente_id)
    if cliente is None:
        raise RegraDeNegocio("Cliente não encontrado.")
    if not cliente["ativo"]:
        raise RegraDeNegocio("O cliente está inativo. Escolha outro ou reative-o.")
    return cliente["id"]


def _detalhe(conn, venda_id: int) -> dict:
    venda = repo.com_nomes(conn, venda_id)
    if venda is None:
        raise RegraDeNegocio("Venda não encontrada.")
    venda["itens"] = repo.itens(conn, venda_id)
    venda["pagamento"] = repo.pagamento(conn, venda_id)
    venda["cancelamento"] = repo.cancelamento(conn, venda_id)
    venda["titulo"] = repo_financeiro.titulo_da_venda(conn, venda_id)
    return venda


# ---- finalização

def finalizar_na_transacao(
    conn, ator_id: int, sessao_id: int, itens, meio: str, chave, valor_recebido=None, referencia=None,
    cliente_id: int | None = None, pedido_id: int | None = None,
) -> dict:
    """Finaliza a venda na transação do chamador, que já autorizou a própria função.

    `itens` é a lista [(produto_id, quantidade)] do carrinho; numa conversão (`pedido_id`) os itens e os
    preços cotados vêm do pedido e `itens` é ignorado. Devolve a venda completa; `repetida` é True quando a
    chave já tinha uma venda (reenvio ou duplo clique): nada é gravado de novo.
    """
    chave = _chave(chave)
    existente = repo.venda_por_chave(conn, chave)
    if existente is not None:
        return {**_detalhe(conn, existente["id"]), "repetida": True}

    caixa.travar_sessao_aberta_na_transacao(conn, sessao_id)
    # reconfere sob a trava da sessão: um reenvio simultâneo esperou aqui e agora enxerga a venda do primeiro
    existente = repo.venda_por_chave(conn, chave)
    if existente is not None:
        return {**_detalhe(conn, existente["id"]), "repetida": True}

    if pedido_id is not None:
        pedido = repo_pedidos.travar(conn, pedido_id)
        if pedido is None:
            raise RegraDeNegocio("Pedido não encontrado.")
        if pedido["status"] != "aberto":
            raise RegraDeNegocio(f"O pedido está {pedido['status']} e não pode ser convertido em venda.")
        linhas = [
            {"produto_id": i["produto_id"], "quantidade": i["quantidade"], "preco_unitario": i["preco_unitario"]}
            for i in repo_pedidos.itens(conn, pedido_id)
        ]
        if not linhas:
            raise RegraDeNegocio("O pedido não tem itens.")
        cliente_id = pedido["cliente_id"]
    else:
        linhas = _itens_do_carrinho(itens)

    validas = _linhas_validas(conn, linhas)
    total = sum((i["quantidade"] * i["preco_unitario"] for i in validas), Decimal("0"))
    if total <= 0:
        raise RegraDeNegocio("O total da venda deve ser maior que zero.")
    recebido, referencia = _pagamento(meio, valor_recebido, referencia, total)
    cliente_id = _cliente(conn, cliente_id)
    em = relogio.agora()

    venda = repo.criar_venda(conn, {
        "sessao_id": sessao_id, "cliente_id": cliente_id, "pedido_id": pedido_id, "total": total,
        "chave_idempotencia": chave, "criado_por": ator_id, "concluida_em": em,
    })
    for item in validas:
        repo.inserir_item(conn, venda["id"], item["produto_id"], item["quantidade"], item["preco_unitario"], item["custo_unitario"])
    repo.inserir_pagamento(conn, venda["id"], meio, total, recebido, referencia)

    # saída de estoque: sem saldo, lança RegraDeNegocio e a transação inteira é desfeita
    estoque.registrar_movimentos_na_transacao(
        conn, ator_id, "saida_venda", [(i["produto_id"], -i["quantidade"]) for i in validas], venda["id"], em=em,
    )
    if meio == "dinheiro":
        caixa.registrar_movimento_na_transacao(conn, ator_id, sessao_id, "venda_dinheiro", total, origem_id=venda["id"], em=em)

    titulo = financeiro.criar_titulo_na_transacao(
        conn, ator_id, "receber", CATEGORIA_VENDA, f"Venda #{venda['id']}", total, relogio.hoje(),
        venda_id=venda["id"], cliente_id=cliente_id, em=em,
    )
    if meio in ("dinheiro", "pix"):  # recebimento já confirmado no balcão; cartão fica a receber
        financeiro.quitar_na_transacao(conn, ator_id, titulo, em, f"Recebido em {ROTULO_MEIO[meio].lower()}")

    if pedido_id is not None:
        repo_pedidos.marcar_convertido(conn, pedido_id, em)
    return {**_detalhe(conn, venda["id"]), "repetida": False}


def finalizar(
    ator_id: int, sessao_id: int, itens, meio: str, chave, valor_recebido=None, referencia=None,
    cliente_id: int | None = None,
) -> dict:
    """Venda direta no balcão (gestor ou operador). `itens` é [(produto_id, quantidade)]; o preço é sempre
    o do cadastro, lido no servidor. Estoque insuficiente, caixa fechado ou qualquer item inválido
    recusam a venda inteira sem efeito parcial."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.VENDA)
        return finalizar_na_transacao(conn, ator_id, sessao_id, itens, meio, chave, valor_recebido, referencia, cliente_id)


# ---- cancelamento

def cancelar(ator_id: int, venda_id: int, motivo, reembolso_confirmado: bool = False) -> dict:
    """Cancelamento integral pelo gestor, só durante o turno de caixa em que a venda ocorreu.

    Repõe o estoque, devolve o dinheiro à gaveta (venda em dinheiro) e reverte o título: aberto vira
    cancelado; liquidado exige `reembolso_confirmado` (o gestor confirma que devolveu o valor ao cliente)
    e gera o estorno. A venda original é preservada e não pode ser cancelada de novo.
    """
    motivo = validacao.texto_obrigatorio(motivo, "o motivo do cancelamento", 200)
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CANCELAR_VENDA)
        origem = repo.com_nomes(conn, venda_id)
        if origem is None:
            raise RegraDeNegocio("Venda não encontrada.")
        try:  # 1) sessão da venda
            caixa.travar_sessao_aberta_na_transacao(conn, origem["sessao_id"])
        except RegraDeNegocio:
            raise RegraDeNegocio(
                "A venda só pode ser cancelada durante o turno de caixa em que ocorreu, e esse caixa já foi fechado."
            ) from None
        venda = repo.travar_venda(conn, venda_id)  # 2) a venda
        if venda["status"] != "concluida":
            raise RegraDeNegocio("Esta venda já foi cancelada.")
        titulo = repo_financeiro.travar_titulo_da_venda(conn, venda_id)  # 3) o título
        liquidado = titulo is not None and titulo["status"] == "liquidado"
        if liquidado and not reembolso_confirmado:
            raise RegraDeNegocio("Confirme que o valor foi devolvido ao cliente para cancelar uma venda já recebida.")
        em = relogio.agora()
        cancelamento = repo.criar_cancelamento(
            conn, venda_id, motivo, ator_id, em,
            ator_id if liquidado else None, em if liquidado else None,
        )
        if titulo is not None:
            if liquidado:
                financeiro.estornar_na_transacao(
                    conn, ator_id, titulo, em, venda_cancelamento_id=cancelamento["id"], observacao=f"Cancelamento da venda #{venda_id}",
                )
            else:
                financeiro.cancelar_na_transacao(conn, titulo, em)
        itens = repo.itens(conn, venda_id)  # 4) estoque, em ordem de produto_id
        estoque.registrar_movimentos_na_transacao(
            conn, ator_id, "entrada_cancelamento", [(i["produto_id"], i["quantidade"]) for i in itens], cancelamento["id"],
            motivo=motivo, em=em,
        )
        if origem["meio"] == "dinheiro":
            caixa.registrar_movimento_na_transacao(
                conn, ator_id, venda["sessao_id"], "devolucao_dinheiro", venda["total"], origem_id=cancelamento["id"], em=em,
            )
        repo.marcar_cancelada(conn, venda_id)
        return _detalhe(conn, venda_id)


# ---- consultas

def buscar_produtos(ator_id: int, busca: str, limite: int = 20) -> list[dict]:
    """Produtos ativos para o balcão, com preço e saldo disponível. Código e código de barras só casam
    por inteiro e vêm primeiro."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CONSULTA_PDV)
        return repo.buscar_produtos(conn, busca, estoque.local_padrao_id(conn), limite)


def obter(ator_id: int, venda_id: int) -> dict:
    """A venda completa (comprovante): itens, pagamento, troco, título e, se houver, o cancelamento.
    O operador só abre as vendas que ele mesmo fez; o gestor abre qualquer uma."""
    with db.transacao() as conn:
        usuario = permissoes.exigir(conn, ator_id, Funcao.VENDA)
        venda = _detalhe(conn, venda_id)
        if venda["criado_por"] != usuario["id"] and not permissoes.perfil_pode(usuario["perfil"], Funcao.HISTORICO_VENDAS):
            raise AcessoNegado("Você só pode ver as vendas que você mesmo fez.")
        return venda


def _limites(inicio, fim) -> tuple:
    """Dias inclusivos (horário da loja) viram o intervalo [início, fim + 1 dia)."""
    ini = fim_ = None
    if inicio is not None:
        ini = datetime.combine(validacao.data(inicio, "a data inicial"), time.min, relogio.FUSO)
    if fim is not None:
        fim_ = datetime.combine(validacao.data(fim, "a data final") + timedelta(days=1), time.min, relogio.FUSO)
    if ini is not None and fim_ is not None and ini >= fim_:
        raise RegraDeNegocio("A data inicial não pode ser depois da final.")
    return ini, fim_


def listar(ator_id: int, inicio=None, fim=None, sessao_id: int | None = None, status: str | None = None, limite: int = 200) -> list[dict]:
    """Histórico de vendas, da mais recente para a mais antiga. O gestor vê as de todos; o operador, só as
    que ele mesmo fez (o filtro é aplicado aqui, não na tela). `inicio` e `fim` são dias (inclusivos)."""
    if status is not None and status not in STATUS:
        raise RegraDeNegocio("Situação de venda inválida.")
    ini, fim_ = _limites(inicio, fim)
    with db.transacao() as conn:
        usuario = permissoes.exigir(conn, ator_id, Funcao.VENDA)
        so_do_ator = not permissoes.perfil_pode(usuario["perfil"], Funcao.HISTORICO_VENDAS)
        return repo.listar(conn, ini, fim_, sessao_id, status, limite, usuario["id"] if so_do_ator else None)


def resumo_por_meio(ator_id: int, sessao_id: int) -> list[dict]:
    """Vendas concluídas do turno por meio de pagamento. Só o dinheiro passa pela gaveta."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.VENDA)
        return repo.resumo_por_meio(conn, sessao_id)
