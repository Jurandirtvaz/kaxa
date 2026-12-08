from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from kaxa import relogio
from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.services import caixa, categorias, parceiros, produtos
from kaxa.services import compras as svc_compras
from kaxa.services import financeiro as svc
from kaxa.services import usuarios as svc_usuarios
from kaxa.services import vendas

GESTORES = ["chefe@exemplo.com"]


@pytest.fixture
def atores(banco):
    chefe = svc_usuarios.resolver_acesso("sub-chefe", "chefe@exemplo.com", "Chefe", GESTORES)
    svc_usuarios.pre_cadastrar(chefe.id, "op@exemplo.com", "Operadora", "operador")
    op = svc_usuarios.resolver_acesso("sub-op", "op@exemplo.com", "Operadora", GESTORES)
    return chefe, op


@pytest.fixture
def base(atores):
    chefe, _ = atores
    cat = categorias.criar(chefe.id, "Bebidas")
    agua = produtos.criar(chefe.id, cat["id"], None, "Agua 500 ml", "8.00", 5, "4.00")
    fornecedor = parceiros.criar(chefe.id, "fornecedor", "Distribuidora X")
    cliente = parceiros.criar(chefe.id, "cliente", "Maria")
    return agua, fornecedor, cliente


def comprar(chefe, agua, fornecedor, quantidade=10, custo="5.00", dias=1, receber=True):
    compra = svc_compras.criar(
        chefe.id, fornecedor["id"], relogio.hoje() + timedelta(days=dias), None, [(agua["id"], quantidade, custo)],
    )
    if receber:
        svc_compras.receber(chefe.id, compra["id"])
    return compra


def categoria(chefe, nome, tipo):
    return next(c for c in svc.listar_categorias(chefe.id, tipo) if c["nome"] == nome)


def vender(op, sessao, agua, meio="dinheiro", quantidade=2, **extra):
    return vendas.finalizar(
        op.id, sessao["id"], [(agua["id"], quantidade)], meio, vendas.nova_chave(),
        "20" if meio == "dinheiro" else None, **extra,
    )


# ---- acesso

def test_operador_nao_acessa_nenhuma_funcao_do_financeiro(atores, base):
    _, op = atores
    for chamada in (
        lambda: svc.painel(op.id),
        lambda: svc.listar_titulos(op.id),
        lambda: svc.fluxo_realizado(op.id),
        lambda: svc.listar_categorias(op.id),
        lambda: svc.quitar(op.id, 1),
        lambda: svc.lancar_avulso(op.id, "pagar", 1, "x", "1", relogio.hoje()),
        lambda: svc.cancelar_avulso(op.id, 1),
        lambda: svc.criar_categoria(op.id, "Nova", "pagar"),
    ):
        with pytest.raises(AcessoNegado):
            chamada()


# ---- critério de aceite: compra de R$ 50 quitada

def test_quitar_compra_de_50_registra_uma_saida_na_data_da_baixa(atores, base):
    chefe, _ = atores
    agua, fornecedor, _ = base
    comprar(chefe, agua, fornecedor)
    titulo = svc.listar_titulos(chefe.id, tipo="pagar")[0]
    assert titulo["valor"] == Decimal("50.00") and titulo["status"] == "aberto" and titulo["origem"] == "compra"
    assert svc.fluxo_realizado(chefe.id)["linhas"] == []  # só emitido, nada realizado

    with relogio.congelado(datetime(2026, 12, 3, 14, 0)):
        svc.quitar(chefe.id, titulo["id"])
    fluxo = svc.fluxo_realizado(chefe.id, "2026-12-03", "2026-12-03")
    assert len(fluxo["linhas"]) == 1
    assert fluxo["saidas"] == Decimal("50.00") and fluxo["entradas"] == Decimal("0") and fluxo["saldo"] == Decimal("-50.00")
    assert fluxo["linhas"][0]["origem"] == "compra" and fluxo["linhas"][0]["parceiro_nome"] == "Distribuidora X"
    assert svc.fluxo_realizado(chefe.id, "2026-12-04", "2026-12-10")["linhas"] == []


def test_quitar_duas_vezes_nao_duplica_a_saida(atores, base):
    chefe, _ = atores
    agua, fornecedor, _ = base
    comprar(chefe, agua, fornecedor)
    titulo = svc.listar_titulos(chefe.id)[0]
    svc.quitar(chefe.id, titulo["id"])
    with pytest.raises(RegraDeNegocio, match="liquidado"):
        svc.quitar(chefe.id, titulo["id"])
    assert svc.fluxo_realizado(chefe.id)["saidas"] == Decimal("50.00")


def test_dia_de_recife_vale_para_baixa_a_noite(atores, base):
    chefe, _ = atores
    agua, fornecedor, _ = base
    comprar(chefe, agua, fornecedor)
    titulo = svc.listar_titulos(chefe.id)[0]
    with relogio.congelado(datetime(2026, 12, 3, 22, 30)):  # 01h30 UTC do dia 4
        svc.quitar(chefe.id, titulo["id"])
    assert svc.fluxo_realizado(chefe.id, "2026-12-03", "2026-12-03")["saidas"] == Decimal("50.00")
    assert svc.fluxo_realizado(chefe.id, "2026-12-04", "2026-12-04")["saidas"] == Decimal("0")


# ---- cartão pendente e venda cancelada

def test_cartao_pendente_so_entra_no_realizado_quando_liquidado(atores, base):
    chefe, op = atores
    agua, fornecedor, cliente = base
    comprar(chefe, agua, fornecedor)
    sessao = caixa.abrir(op.id, "40")
    venda = vender(op, sessao, agua, meio="cartao", cliente_id=cliente["id"])
    titulo = venda["titulo"]
    assert titulo["status"] == "aberto"
    assert svc.fluxo_realizado(chefe.id)["entradas"] == Decimal("0")

    svc.quitar(chefe.id, titulo["id"], "Repasse da operadora")
    fluxo = svc.fluxo_realizado(chefe.id)
    assert fluxo["entradas"] == Decimal("16.00") and fluxo["linhas"][0]["origem"] == "venda"
    assert fluxo["linhas"][0]["parceiro_nome"] == "Maria"


def test_venda_cancelada_aparece_como_estorno_no_fluxo(atores, base):
    chefe, op = atores
    agua, fornecedor, _ = base
    comprar(chefe, agua, fornecedor)
    sessao = caixa.abrir(op.id, "40")
    venda = vender(op, sessao, agua)
    assert svc.fluxo_realizado(chefe.id)["entradas"] == Decimal("16.00")

    vendas.cancelar(chefe.id, venda["id"], "Cliente desistiu", reembolso_confirmado=True)
    fluxo = svc.fluxo_realizado(chefe.id)
    assert fluxo["entradas"] == Decimal("16.00") and fluxo["saidas"] == Decimal("16.00") and fluxo["saldo"] == Decimal("0")
    assert {l["evento"] for l in fluxo["linhas"]} == {"baixa", "estorno"}
    assert any(l["venda_cancelamento_id"] is not None for l in fluxo["linhas"])


def test_gaveta_fica_fora_do_fluxo(atores, base):
    chefe, op = atores
    sessao = caixa.abrir(op.id, "40")
    caixa.suprimento(op.id, sessao["id"], "10", "Troco")
    caixa.sangria(op.id, sessao["id"], "5", "Deposito")
    fluxo = svc.fluxo_realizado(chefe.id)
    assert fluxo["linhas"] == [] and fluxo["saldo"] == Decimal("0")


# ---- painel

def test_painel_separa_pedido_aberto_a_pagar_vencido_e_a_receber(atores, base):
    chefe, op = atores
    agua, fornecedor, cliente = base
    with relogio.congelado(datetime(2026, 11, 1, 10, 0)):
        antiga = svc_compras.criar(chefe.id, fornecedor["id"], "2026-11-05", None, [(agua["id"], 10, "5.00")])
        svc_compras.receber(chefe.id, antiga["id"])        # R$ 50, vencida
    comprar(chefe, agua, fornecedor, quantidade=2, custo="3.00", dias=10)  # R$ 6, a vencer
    comprar(chefe, agua, fornecedor, quantidade=4, custo="2.50", receber=False)  # pedido de R$ 10, sem título
    sessao = caixa.abrir(op.id, "40")
    vender(op, sessao, agua, meio="cartao", cliente_id=cliente["id"])  # R$ 16 a receber

    p = svc.painel(chefe.id)
    assert p["pagar"]["total"] == Decimal("56.00") and p["pagar"]["vencido"] == Decimal("50.00")
    assert p["pagar"]["qtd"] == 2 and p["pagar"]["qtd_vencidos"] == 1
    assert p["receber"]["total"] == Decimal("16.00") and p["receber"]["vencido"] == Decimal("0")
    assert p["pedidos_abertos"]["qtd"] == 1 and p["pedidos_abertos"]["valor"] == Decimal("10.00")
    [forn] = p["por_fornecedor"]
    assert forn["nome"] == "Distribuidora X" and forn["total"] == Decimal("56.00") and forn["vencido"] == Decimal("50.00")
    [cli] = p["por_cliente"]
    assert cli["nome"] == "Maria" and cli["total"] == Decimal("16.00")
    assert [t["vencido"] for t in svc.listar_titulos(chefe.id, tipo="pagar", so_vencidos=True)] == [True]


def test_painel_vazio_tem_zeros(atores):
    chefe, _ = atores
    p = svc.painel(chefe.id)
    assert p["pagar"]["total"] == 0 and p["receber"]["total"] == 0
    assert p["por_fornecedor"] == [] and p["por_cliente"] == [] and p["pedidos_abertos"]["qtd"] == 0


def test_quitar_tira_o_valor_do_painel(atores, base):
    chefe, _ = atores
    agua, fornecedor, _ = base
    comprar(chefe, agua, fornecedor)
    titulo = svc.listar_titulos(chefe.id)[0]
    svc.quitar(chefe.id, titulo["id"])
    assert svc.painel(chefe.id)["pagar"]["total"] == Decimal("0")


# ---- lançamento avulso

def test_despesa_avulsa_fica_aberta_e_depois_e_quitada(atores, base):
    chefe, _ = atores
    aluguel = categoria(chefe, "Aluguel", "pagar")
    titulo = svc.lancar_avulso(chefe.id, "pagar", aluguel["id"], "Aluguel de dezembro", "1200,50", relogio.hoje() + timedelta(days=5))
    assert titulo["status"] == "aberto" and titulo["valor"] == Decimal("1200.50") and titulo["compra_id"] is None
    assert svc.painel(chefe.id)["pagar"]["total"] == Decimal("1200.50")
    assert svc.painel(chefe.id)["por_fornecedor"][0]["nome"] == "Sem vínculo"
    svc.quitar(chefe.id, titulo["id"])
    assert svc.fluxo_realizado(chefe.id)["saidas"] == Decimal("1200.50")


def test_receita_avulsa_ja_liquidada_entra_no_fluxo_de_hoje(atores, base):
    chefe, _ = atores
    _, _, cliente = base
    outras = categoria(chefe, "Outras receitas", "receber")
    titulo = svc.lancar_avulso(
        chefe.id, "receber", outras["id"], "Aluguel do espaço", "300", relogio.hoje(), cliente_id=cliente["id"], ja_liquidado=True,
    )
    assert titulo["status"] == "liquidado"
    fluxo = svc.fluxo_realizado(chefe.id, relogio.hoje(), relogio.hoje())
    assert fluxo["entradas"] == Decimal("300.00") and fluxo["linhas"][0]["origem"] == "avulso"


def test_lancamento_avulso_valida_entrada(atores, base):
    chefe, _ = atores
    _, fornecedor, cliente = base
    aluguel = categoria(chefe, "Aluguel", "pagar")
    receita = categoria(chefe, "Outras receitas", "receber")
    compra = categoria(chefe, "Compra de mercadorias", "pagar")
    hoje = relogio.hoje()
    casos = [
        (("pagar", receita["id"], "x", "10", hoje), {}, "mesmo tipo"),
        (("receber", aluguel["id"], "x", "10", hoje), {}, "mesmo tipo"),
        (("pagar", compra["id"], "x", "10", hoje), {}, "compra ou da venda"),
        (("pagar", aluguel["id"], "  ", "10", hoje), {}, "descrição"),
        (("pagar", aluguel["id"], "x", "0", hoje), {}, "maior que zero"),
        (("pagar", aluguel["id"], "x", "abc", hoje), {}, "em reais"),
        (("pagar", aluguel["id"], "x", "10", "ontem"), {}, "data válida"),
        (("pagar", aluguel["id"], "x", "10", hoje), {"cliente_id": cliente["id"]}, "não leva cliente"),
        (("receber", receita["id"], "x", "10", hoje), {"fornecedor_id": fornecedor["id"]}, "não leva fornecedor"),
        (("pagar", 9999, "x", "10", hoje), {}, "mesmo tipo"),
        (("transferir", aluguel["id"], "x", "10", hoje), {}, "Tipo inválido"),
    ]
    for args, extra, mensagem in casos:
        with pytest.raises(RegraDeNegocio, match=mensagem):
            svc.lancar_avulso(chefe.id, *args, **extra)
    assert svc.listar_titulos(chefe.id) == []


def test_avulso_com_fornecedor_ou_cliente_inativo_e_recusado(atores, base):
    chefe, _ = atores
    _, fornecedor, _ = base
    parceiros.definir_ativo(chefe.id, "fornecedor", fornecedor["id"], False)
    aluguel = categoria(chefe, "Aluguel", "pagar")
    with pytest.raises(RegraDeNegocio, match="fornecedor ativo"):
        svc.lancar_avulso(chefe.id, "pagar", aluguel["id"], "x", "10", relogio.hoje(), fornecedor_id=fornecedor["id"])


def test_cancelar_avulso_so_aberto_e_sem_origem(atores, base):
    chefe, _ = atores
    agua, fornecedor, _ = base
    aluguel = categoria(chefe, "Aluguel", "pagar")
    avulso = svc.lancar_avulso(chefe.id, "pagar", aluguel["id"], "x", "10", relogio.hoje())
    assert svc.cancelar_avulso(chefe.id, avulso["id"])["status"] == "cancelado"
    with pytest.raises(RegraDeNegocio, match="cancelado"):
        svc.cancelar_avulso(chefe.id, avulso["id"])
    with pytest.raises(RegraDeNegocio, match="cancelado"):
        svc.quitar(chefe.id, avulso["id"])

    comprar(chefe, agua, fornecedor)
    da_compra = next(t for t in svc.listar_titulos(chefe.id, status="aberto"))
    with pytest.raises(RegraDeNegocio, match="documento de origem"):
        svc.cancelar_avulso(chefe.id, da_compra["id"])
    with pytest.raises(RegraDeNegocio, match="não encontrado"):
        svc.cancelar_avulso(chefe.id, 9999)


# ---- detalhe e trilha

def test_obter_titulo_mostra_origem_e_trilha_de_baixa_e_estorno(atores, base):
    chefe, op = atores
    agua, fornecedor, _ = base
    comprar(chefe, agua, fornecedor)
    sessao = caixa.abrir(op.id, "40")
    venda = vender(op, sessao, agua)
    vendas.cancelar(chefe.id, venda["id"], "Erro de digitação", reembolso_confirmado=True)

    t = svc.obter_titulo(chefe.id, venda["titulo"]["id"])
    assert t["origem"] == "venda" and t["venda_id"] == venda["id"] and t["status"] == "estornado"
    assert [b["tipo"] for b in t["baixas"]] == ["baixa", "estorno"]
    assert t["baixas"][1]["venda_cancelamento_id"] is not None
    with pytest.raises(RegraDeNegocio, match="não encontrado"):
        svc.obter_titulo(chefe.id, 9999)


def test_listar_titulos_filtra_e_valida(atores, base):
    chefe, _ = atores
    agua, fornecedor, _ = base
    comprar(chefe, agua, fornecedor)
    assert len(svc.listar_titulos(chefe.id, fornecedor_id=fornecedor["id"])) == 1
    assert svc.listar_titulos(chefe.id, tipo="receber") == []
    assert svc.listar_titulos(chefe.id, status="liquidado") == []
    with pytest.raises(RegraDeNegocio):
        svc.listar_titulos(chefe.id, tipo="x")
    with pytest.raises(RegraDeNegocio):
        svc.listar_titulos(chefe.id, status="x")


def test_fluxo_rejeita_periodo_invertido(atores):
    chefe, _ = atores
    with pytest.raises(RegraDeNegocio, match="depois da final"):
        svc.fluxo_realizado(chefe.id, "2026-12-10", "2026-12-01")


# ---- categorias

def test_categorias_criar_duplicada_e_inativar(atores):
    chefe, _ = atores
    nova = svc.criar_categoria(chefe.id, "Manutenção", "pagar")
    assert nova["ativo"] and nova["tipo"] == "pagar"
    with pytest.raises(RegraDeNegocio, match="Já existe"):
        svc.criar_categoria(chefe.id, " manutenção ", "pagar")
    with pytest.raises(RegraDeNegocio, match="Já existe"):
        svc.criar_categoria(chefe.id, "Manutenção", "receber")
    with pytest.raises(RegraDeNegocio, match="Tipo inválido"):
        svc.criar_categoria(chefe.id, "Outra", "x")

    svc.definir_categoria_ativa(chefe.id, nova["id"], False)
    assert nova["id"] not in [c["id"] for c in svc.listar_categorias(chefe.id, "pagar")]
    assert nova["id"] in [c["id"] for c in svc.listar_categorias(chefe.id, "pagar", incluir_inativas=True)]
    with pytest.raises(RegraDeNegocio, match="inativa"):
        svc.lancar_avulso(chefe.id, "pagar", nova["id"], "x", "10", relogio.hoje())

    for nome, tipo in (("Compra de mercadorias", "pagar"), ("Venda de mercadorias", "receber")):
        with pytest.raises(RegraDeNegocio, match="usada pelo sistema"):
            svc.definir_categoria_ativa(chefe.id, categoria(chefe, nome, tipo)["id"], False)
    with pytest.raises(RegraDeNegocio, match="não encontrada"):
        svc.definir_categoria_ativa(chefe.id, 9999, False)
