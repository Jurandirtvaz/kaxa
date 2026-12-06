from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal

import psycopg
import pytest

from kaxa import db, relogio
from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.repositories import compras as repo
from kaxa.services import categorias, parceiros, produtos
from kaxa.services import compras as svc
from kaxa.services import estoque
from kaxa.services import usuarios as svc_usuarios

GESTORES = ["chefe@exemplo.com"]


@pytest.fixture
def atores(banco):
    chefe = svc_usuarios.resolver_acesso("sub-chefe", "chefe@exemplo.com", "Chefe", GESTORES)
    svc_usuarios.pre_cadastrar(chefe.id, "op@exemplo.com", "Operadora", "operador")
    op = svc_usuarios.resolver_acesso("sub-op", "op@exemplo.com", "Operadora", GESTORES)
    return chefe, op


@pytest.fixture
def fornecedor(atores):
    return parceiros.criar(atores[0].id, "fornecedor", "Distribuidora X")


@pytest.fixture
def agua(atores):
    chefe, _ = atores
    cat = categorias.criar(chefe.id, "Bebidas")
    return produtos.criar(chefe.id, cat["id"], "7891000100103", "Agua 500 ml", "8.00", 5, "4.00")


@pytest.fixture
def suco(atores, agua):
    return produtos.criar(atores[0].id, agua["categoria_id"], None, "Suco", "6.00", 2)  # sem custo cadastrado


def amanha():
    return relogio.hoje() + timedelta(days=1)


def compra_com(chefe, fornecedor, itens, vencimento=None):
    """Abre a compra já com os itens [(produto, quantidade, custo)]."""
    return svc.criar(
        chefe.id, fornecedor["id"], vencimento or amanha(), None,
        [(produto["id"], quantidade, custo) for produto, quantidade, custo in itens],
    )


def compra_sem_itens(chefe, fornecedor):
    """O serviço não abre compra sem itens; o repositório sim. Serve para provar as defesas que restam."""
    with db.transacao() as conn:
        return repo.criar(conn, fornecedor["id"], amanha(), None, chefe.id, relogio.agora())


def contagem(banco, tabela):
    with banco() as conn:
        return conn.execute(f"SELECT count(*) AS n FROM {tabela}").fetchone()["n"]


def saldo_de(chefe, produto):
    return next(p["quantidade"] for p in estoque.saldos(chefe.id, incluir_inativos=True) if p["id"] == produto["id"])


def custo_de(chefe, produto):
    return next(p["custo"] for p in produtos.listar(chefe.id) if p["id"] == produto["id"])


# ---- critério de aceite: receber 10 x R$ 5 soma 10 ao saldo e gera título de R$ 50

def test_receber_10_a_5_soma_saldo_e_gera_titulo_de_50(atores, fornecedor, agua, banco):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 10, "5.00")])
    recebida = svc.receber(chefe.id, compra["id"])

    assert recebida["status"] == "recebida" and recebida["total"] == Decimal("50.00")
    assert recebida["recebido_por"] == chefe.id and recebida["recebido_em"] is not None
    assert saldo_de(chefe, agua) == 10

    detalhe = svc.obter(chefe.id, compra["id"])
    titulo = detalhe["titulo"]
    assert (titulo["tipo"], titulo["status"], titulo["valor"]) == ("pagar", "aberto", Decimal("50.00"))
    assert titulo["vencimento"] == amanha() and titulo["fornecedor_id"] == fornecedor["id"]
    assert titulo["descricao"] == f"Compra #{compra['id']} - Distribuidora X"

    mov = estoque.historico(chefe.id, agua["id"])[0]
    assert (mov["tipo"], mov["quantidade"], mov["saldo_apos"]) == ("entrada_compra", 10, 10)
    assert mov["origem"] == f"Compra #{compra['id']}" and mov["responsavel"] == "Chefe"


def test_recebimento_atualiza_o_custo_atual_do_produto(atores, fornecedor, agua):
    chefe, _ = atores
    assert custo_de(chefe, agua) == Decimal("4.00")
    svc.receber(chefe.id, compra_com(chefe, fornecedor, [(agua, 10, "5.00")])["id"])
    assert custo_de(chefe, agua) == Decimal("5.00")  # custo da última compra recebida


def test_pedido_aberto_nao_mexe_em_estoque_nem_gera_titulo(atores, fornecedor, agua, banco):
    chefe, _ = atores
    compra_com(chefe, fornecedor, [(agua, 10, "5.00")])
    assert saldo_de(chefe, agua) == 0
    assert contagem(banco, "titulo") == 0 and contagem(banco, "estoque_movimento") == 0
    assert custo_de(chefe, agua) == Decimal("4.00")


# ---- repetir a confirmação não duplica os efeitos

def test_repetir_o_recebimento_nao_duplica_nada(atores, fornecedor, agua, banco):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 10, "5.00")])
    primeira = svc.receber(chefe.id, compra["id"])
    segunda = svc.receber(chefe.id, compra["id"])
    assert segunda["recebido_em"] == primeira["recebido_em"]
    assert saldo_de(chefe, agua) == 10
    assert contagem(banco, "titulo") == 1 and contagem(banco, "estoque_movimento") == 1


def test_recebimentos_simultaneos_aplicam_os_efeitos_uma_vez(atores, fornecedor, agua, banco):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 10, "5.00")])
    with ThreadPoolExecutor(max_workers=4) as pool:
        resultados = list(pool.map(lambda _: svc.receber(chefe.id, compra["id"])["status"], range(4)))
    assert resultados == ["recebida"] * 4
    assert saldo_de(chefe, agua) == 10
    assert contagem(banco, "titulo") == 1 and contagem(banco, "estoque_movimento") == 1


# ---- uma falha interrompe e reverte a operação inteira

def test_falha_no_meio_do_recebimento_reverte_tudo(atores, fornecedor, agua, banco, monkeypatch):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 10, "5.00")])

    def falha(*args, **kwargs):
        raise RuntimeError("queda no meio")

    with monkeypatch.context() as parcial:
        parcial.setattr(estoque, "registrar_movimentos_na_transacao", falha)  # roda depois de criar o título
        with pytest.raises(RuntimeError):
            svc.receber(chefe.id, compra["id"])

    assert svc.obter(chefe.id, compra["id"])["status"] == "aberta"
    assert contagem(banco, "titulo") == 0 and contagem(banco, "estoque_movimento") == 0
    assert saldo_de(chefe, agua) == 0 and custo_de(chefe, agua) == Decimal("4.00")
    # e a compra ainda pode ser recebida depois
    assert svc.receber(chefe.id, compra["id"])["status"] == "recebida"
    assert saldo_de(chefe, agua) == 10


# ---- validações do recebimento

def test_receber_exige_itens_e_total_positivo(atores, fornecedor, agua, banco):
    chefe, _ = atores
    vazia = compra_sem_itens(chefe, fornecedor)
    with pytest.raises(RegraDeNegocio, match="não tem itens"):
        svc.receber(chefe.id, vazia["id"])
    brinde = compra_com(chefe, fornecedor, [(agua, 5, "0")])
    with pytest.raises(RegraDeNegocio, match="maior que zero"):
        svc.receber(chefe.id, brinde["id"])
    assert contagem(banco, "titulo") == 0 and saldo_de(chefe, agua) == 0


def test_receber_com_fornecedor_inativo_e_recusado(atores, fornecedor, agua):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 1, "5.00")])
    parceiros.definir_ativo(chefe.id, "fornecedor", fornecedor["id"], False)
    with pytest.raises(RegraDeNegocio, match="inativo"):
        svc.receber(chefe.id, compra["id"])
    assert saldo_de(chefe, agua) == 0


# ---- abertura com itens

def test_abrir_compra_com_itens_grava_tudo_de_uma_vez(atores, fornecedor, agua, suco, banco):
    chefe, _ = atores
    compra = svc.criar(chefe.id, fornecedor["id"], amanha(), "  urgente ", [(agua["id"], 10, "5.00"), (suco["id"], 4, "2,50")])
    detalhe = svc.obter(chefe.id, compra["id"])
    assert (detalhe["status"], detalhe["observacao"], detalhe["vencimento"]) == ("aberta", "urgente", amanha())
    assert [(i["produto_nome"], i["quantidade"], i["custo_unitario"]) for i in detalhe["itens"]] == [
        ("Agua 500 ml", 10, Decimal("5.00")), ("Suco", 4, Decimal("2.50")),
    ]
    assert detalhe["valor"] == Decimal("60.00")
    # abrir não mexe em estoque, não gera conta a pagar e não altera o custo do produto
    assert saldo_de(chefe, agua) == 0 and contagem(banco, "titulo") == 0 and contagem(banco, "estoque_movimento") == 0
    assert custo_de(chefe, agua) == Decimal("4.00")


@pytest.mark.parametrize("itens", [[], None, ()])
def test_abrir_compra_sem_itens_e_recusado(atores, fornecedor, banco, itens):
    chefe, _ = atores
    with pytest.raises(RegraDeNegocio, match="ao menos um item"):
        svc.criar(chefe.id, fornecedor["id"], amanha(), None, itens)
    assert contagem(banco, "compra") == 0


def test_item_invalido_na_abertura_nao_deixa_compra_pela_metade(atores, fornecedor, agua, suco, banco):
    chefe, _ = atores
    with pytest.raises(RegraDeNegocio, match="maior que zero"):
        svc.criar(chefe.id, fornecedor["id"], amanha(), None, [(agua["id"], 5, "5.00"), (suco["id"], 0, "2.00")])
    with pytest.raises(RegraDeNegocio, match="Informe o custo de Suco"):
        svc.criar(chefe.id, fornecedor["id"], amanha(), None, [(agua["id"], 5, "5.00"), (suco["id"], 1, None)])
    with pytest.raises(RegraDeNegocio, match="não encontrado"):
        svc.criar(chefe.id, fornecedor["id"], amanha(), None, [(agua["id"], 5, "5.00"), (99999, 1, "1")])
    assert contagem(banco, "compra") == 0 and contagem(banco, "compra_item") == 0


def test_produto_repetido_na_abertura_substitui_quantidade_e_custo(atores, fornecedor, agua):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 3, "5.00"), (agua, 7, "6.00")])
    itens = svc.obter(chefe.id, compra["id"])["itens"]
    assert [(i["quantidade"], i["custo_unitario"]) for i in itens] == [(7, Decimal("6.00"))]


# ---- itens

def test_item_sem_custo_usa_o_custo_do_produto_ou_exige_informar(atores, fornecedor, agua, suco):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 3, None)])
    assert svc.obter(chefe.id, compra["id"])["itens"][0]["custo_unitario"] == Decimal("4.00")
    with pytest.raises(RegraDeNegocio, match="Informe o custo de Suco"):
        svc.salvar_item(chefe.id, compra["id"], suco["id"], 3)
    assert svc.salvar_item(chefe.id, compra["id"], suco["id"], 3, "2,50")["custo_unitario"] == Decimal("2.50")


def test_repetir_o_produto_substitui_quantidade_e_custo(atores, fornecedor, agua):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 3, "5.00")])
    svc.salvar_item(chefe.id, compra["id"], agua["id"], 7, "6.00")
    itens = svc.obter(chefe.id, compra["id"])["itens"]
    assert [(i["quantidade"], i["custo_unitario"]) for i in itens] == [(7, Decimal("6.00"))]


def test_remover_item(atores, fornecedor, agua, suco):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 3, "5.00"), (suco, 1, "2.00")])
    svc.remover_item(chefe.id, compra["id"], suco["id"])
    assert [i["produto_nome"] for i in svc.obter(chefe.id, compra["id"])["itens"]] == ["Agua 500 ml"]
    with pytest.raises(RegraDeNegocio, match="não está na compra"):
        svc.remover_item(chefe.id, compra["id"], suco["id"])


def test_nao_remove_o_ultimo_item_da_compra_aberta(atores, fornecedor, agua):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 3, "5.00")])
    with pytest.raises(RegraDeNegocio, match="não pode ficar sem itens"):
        svc.remover_item(chefe.id, compra["id"], agua["id"])
    assert len(svc.obter(chefe.id, compra["id"])["itens"]) == 1


@pytest.mark.parametrize("quantidade, custo, mensagem", [
    (0, "5", "maior que zero"),
    (-1, "5", "entre 0"),
    ("abc", "5", "inteiro"),
    (1, "-2", "maior que zero"),
    (1, "abc", "reais"),
])
def test_item_invalido_e_recusado(atores, fornecedor, agua, suco, banco, quantidade, custo, mensagem):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 1, "5.00")])
    with pytest.raises(RegraDeNegocio, match=mensagem):
        svc.salvar_item(chefe.id, compra["id"], suco["id"], quantidade, custo)
    assert [i["produto_nome"] for i in svc.obter(chefe.id, compra["id"])["itens"]] == ["Agua 500 ml"]
    with pytest.raises(RegraDeNegocio, match=mensagem):  # na abertura vale a mesma regra
        svc.criar(chefe.id, fornecedor["id"], amanha(), None, [(suco["id"], quantidade, custo)])
    assert contagem(banco, "compra") == 1


def test_produto_inativo_nao_entra_na_compra(atores, fornecedor, agua, suco):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(suco, 1, "2.00")])
    produtos.definir_ativo(chefe.id, agua["id"], False)
    with pytest.raises(RegraDeNegocio, match="inativo"):
        svc.salvar_item(chefe.id, compra["id"], agua["id"], 1, "5")
    with pytest.raises(RegraDeNegocio, match="inativo"):
        compra_com(chefe, fornecedor, [(agua, 1, "5.00")])


# ---- cabeçalho

def test_vencimento_anterior_a_hoje_e_recusado_e_data_invalida_tambem(atores, fornecedor, agua):
    chefe, _ = atores
    itens = [(agua["id"], 1, "5.00")]
    with pytest.raises(RegraDeNegocio, match="anterior a hoje"):
        svc.criar(chefe.id, fornecedor["id"], relogio.hoje() - timedelta(days=1), None, itens)
    with pytest.raises(RegraDeNegocio, match="data válida"):
        svc.criar(chefe.id, fornecedor["id"], "31/02/2026", None, itens)
    assert svc.criar(chefe.id, fornecedor["id"], relogio.hoje().isoformat(), None, itens)["vencimento"] == relogio.hoje()


def test_fornecedor_inativo_ou_inexistente_nao_abre_compra(atores, fornecedor, agua):
    chefe, _ = atores
    itens = [(agua["id"], 1, "5.00")]
    with pytest.raises(RegraDeNegocio, match="não encontrado"):
        svc.criar(chefe.id, 99999, amanha(), None, itens)
    parceiros.definir_ativo(chefe.id, "fornecedor", fornecedor["id"], False)
    with pytest.raises(RegraDeNegocio, match="inativo"):
        svc.criar(chefe.id, fornecedor["id"], amanha(), None, itens)


def test_atualizar_cabecalho_da_compra_aberta(atores, fornecedor, agua):
    chefe, _ = atores
    outro = parceiros.criar(chefe.id, "fornecedor", "Atacado Y")
    compra = svc.criar(chefe.id, fornecedor["id"], amanha(), "primeira", [(agua["id"], 1, "5.00")])
    nova = svc.atualizar(chefe.id, compra["id"], outro["id"], amanha() + timedelta(days=5), "trocada")
    assert (nova["fornecedor_id"], nova["observacao"]) == (outro["id"], "trocada")


# ---- cancelamento e estados finais

def test_cancelar_compra_aberta_e_estado_final(atores, fornecedor, agua, banco):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 10, "5.00")])
    assert svc.cancelar(chefe.id, compra["id"])["status"] == "cancelada"
    assert saldo_de(chefe, agua) == 0 and contagem(banco, "titulo") == 0
    for acao in (
        lambda: svc.receber(chefe.id, compra["id"]),
        lambda: svc.cancelar(chefe.id, compra["id"]),
        lambda: svc.salvar_item(chefe.id, compra["id"], agua["id"], 1, "5"),
        lambda: svc.remover_item(chefe.id, compra["id"], agua["id"]),
        lambda: svc.atualizar(chefe.id, compra["id"], fornecedor["id"], amanha()),
    ):
        with pytest.raises(RegraDeNegocio, match="cancelada"):
            acao()


def test_compra_recebida_nao_e_cancelada_nem_editada(atores, fornecedor, agua):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 10, "5.00")])
    svc.receber(chefe.id, compra["id"])
    with pytest.raises(RegraDeNegocio, match="recebida"):
        svc.cancelar(chefe.id, compra["id"])
    with pytest.raises(RegraDeNegocio, match="recebida"):
        svc.salvar_item(chefe.id, compra["id"], agua["id"], 99, "9")
    assert saldo_de(chefe, agua) == 10


# ---- regras no banco (rede de segurança)

def test_banco_barra_item_e_exclusao_de_compra_recebida(atores, fornecedor, agua, banco):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 10, "5.00")])
    svc.receber(chefe.id, compra["id"])
    with pytest.raises(psycopg.errors.CheckViolation):
        with banco() as conn:
            conn.execute("UPDATE compra_item SET quantidade = 99 WHERE compra_id = %s", (compra["id"],))
    with pytest.raises(psycopg.errors.CheckViolation):
        with banco() as conn:
            conn.execute("DELETE FROM compra WHERE id = %s", (compra["id"],))


def test_banco_barra_segundo_titulo_para_a_mesma_compra(atores, fornecedor, agua, banco):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 10, "5.00")])
    svc.receber(chefe.id, compra["id"])
    with pytest.raises(psycopg.errors.UniqueViolation):
        with banco() as conn:
            conn.execute(
                "INSERT INTO titulo (tipo, categoria_financeira_id, descricao, valor, vencimento, compra_id, criado_por) "
                "SELECT 'pagar', id, 'duplicado', 1, current_date, %s, %s FROM categoria_financeira WHERE nome = 'Compra de mercadorias'",
                (compra["id"], chefe.id),
            )


def test_banco_barra_categoria_de_receita_em_conta_a_pagar(atores, banco):
    chefe, _ = atores
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        with banco() as conn:
            conn.execute(
                "INSERT INTO titulo (tipo, categoria_financeira_id, descricao, valor, vencimento, criado_por) "
                "SELECT 'pagar', id, 'x', 1, current_date, %s FROM categoria_financeira WHERE nome = 'Venda de mercadorias'",
                (chefe.id,),
            )


def test_banco_barra_fornecedor_em_conta_a_receber_e_valor_zero(atores, fornecedor, banco):
    chefe, _ = atores
    with pytest.raises(psycopg.errors.CheckViolation):
        with banco() as conn:
            conn.execute(
                "INSERT INTO titulo (tipo, categoria_financeira_id, descricao, valor, vencimento, fornecedor_id, criado_por) "
                "SELECT 'receber', id, 'x', 1, current_date, %s, %s FROM categoria_financeira WHERE nome = 'Venda de mercadorias'",
                (fornecedor["id"], chefe.id),
            )
    with pytest.raises(psycopg.errors.CheckViolation):
        with banco() as conn:
            conn.execute(
                "INSERT INTO titulo (tipo, categoria_financeira_id, descricao, valor, vencimento, criado_por) "
                "SELECT 'pagar', id, 'x', 0, current_date, %s FROM categoria_financeira WHERE nome = 'Aluguel'",
                (chefe.id,),
            )


def test_banco_exige_uma_unica_origem_no_movimento(atores, fornecedor, agua, banco):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 1, "5.00")])
    inv = estoque.contar(chefe.id, "x", {agua["id"]: 1})["inventario"]["id"]
    with pytest.raises(psycopg.errors.CheckViolation):
        with banco() as conn:
            local = estoque.local_padrao_id(conn)
            conn.execute(
                "INSERT INTO estoque_movimento (produto_id, local_id, tipo, quantidade, saldo_apos, compra_id, inventario_id, motivo, criado_por) "
                "VALUES (%s, %s, 'ajuste_inventario', 1, 2, %s, %s, 'x', %s)",
                (agua["id"], local, compra["id"], inv, chefe.id),
            )


# ---- por fornecedor: pedido em aberto x a pagar x vencido

def test_resumo_separa_pedido_aberto_de_a_pagar_e_destaca_vencido(atores, fornecedor, agua, suco):
    chefe, _ = atores
    with relogio.congelado(datetime(2026, 10, 1, 10, 0)):  # compra antiga: vencimento já passou
        antiga = compra_com(chefe, fornecedor, [(agua, 10, "5.00")], vencimento=datetime(2026, 10, 10).date())
        svc.receber(chefe.id, antiga["id"])
    recente = compra_com(chefe, fornecedor, [(agua, 2, "5.00")], vencimento=amanha())
    svc.receber(chefe.id, recente["id"])
    compra_com(chefe, fornecedor, [(suco, 4, "2.50")])  # pedido aberto: ainda não é dívida
    cancelada = compra_com(chefe, fornecedor, [(suco, 100, "9.00")])
    svc.cancelar(chefe.id, cancelada["id"])

    linha = next(r for r in svc.resumo_por_fornecedor(chefe.id) if r["id"] == fornecedor["id"])
    assert linha["pedidos_abertos"] == 1 and linha["valor_pedidos_abertos"] == Decimal("10.00")
    assert linha["a_pagar"] == Decimal("60.00") and linha["titulos_abertos"] == 2
    assert linha["vencido"] == Decimal("50.00")
    assert linha["compras_recebidas"] == 2 and linha["total_comprado"] == Decimal("60.00")


def test_resumo_inclui_fornecedor_sem_compras_zerado(atores, fornecedor):
    chefe, _ = atores
    linha = next(r for r in svc.resumo_por_fornecedor(chefe.id) if r["id"] == fornecedor["id"])
    assert (linha["a_pagar"], linha["vencido"], linha["pedidos_abertos"]) == (0, 0, 0)


# ---- consultas

def test_listar_filtra_por_fornecedor_e_situacao(atores, fornecedor, agua):
    chefe, _ = atores
    outro = parceiros.criar(chefe.id, "fornecedor", "Atacado Y")
    a = compra_com(chefe, fornecedor, [(agua, 1, "5")])
    b = compra_com(chefe, outro, [(agua, 2, "5")])
    svc.receber(chefe.id, b["id"])
    assert [c["id"] for c in svc.listar(chefe.id)] == [b["id"], a["id"]]  # mais recente primeiro
    assert [c["id"] for c in svc.listar(chefe.id, fornecedor["id"])] == [a["id"]]
    recebidas = svc.listar(chefe.id, status="recebida")
    assert [(c["id"], c["valor"], c["titulo_status"]) for c in recebidas] == [(b["id"], Decimal("10.00"), "aberto")]
    with pytest.raises(RegraDeNegocio):
        svc.listar(chefe.id, status="inexistente")


def test_obter_compra_inexistente(atores):
    with pytest.raises(RegraDeNegocio, match="não encontrada"):
        svc.obter(atores[0].id, 99999)


def test_momento_do_recebimento_usa_o_relogio_da_loja(atores, fornecedor, agua):
    chefe, _ = atores
    compra = compra_com(chefe, fornecedor, [(agua, 1, "5.00")])
    with relogio.congelado(datetime(2026, 11, 20, 22, 30)):
        recebida = svc.receber(chefe.id, compra["id"])
    assert recebida["recebido_em"].astimezone(relogio.FUSO).strftime("%Y-%m-%d %H:%M") == "2026-11-20 22:30"
    titulo = svc.obter(chefe.id, compra["id"])["titulo"]
    assert titulo["criado_em"] == recebida["recebido_em"]
    assert estoque.historico(chefe.id, agua["id"])[0]["criado_em"] == recebida["recebido_em"]


# ---- autorização

def test_operador_nao_acessa_compras(atores, fornecedor, agua):
    chefe, op = atores
    compra = compra_com(chefe, fornecedor, [(agua, 1, "5")])
    for acao in (
        lambda: svc.criar(op.id, fornecedor["id"], amanha(), None, [(agua["id"], 1, "5")]),
        lambda: svc.salvar_item(op.id, compra["id"], agua["id"], 1, "5"),
        lambda: svc.receber(op.id, compra["id"]),
        lambda: svc.cancelar(op.id, compra["id"]),
        lambda: svc.obter(op.id, compra["id"]),
        lambda: svc.listar(op.id),
        lambda: svc.resumo_por_fornecedor(op.id),
    ):
        with pytest.raises(AcessoNegado):
            acao()
    assert svc.obter(chefe.id, compra["id"])["status"] == "aberta"
