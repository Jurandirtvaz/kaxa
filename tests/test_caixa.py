from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal

import psycopg
import pytest

from kaxa import db, relogio
from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.services import caixa as svc
from kaxa.services import usuarios as svc_usuarios

GESTORES = ["chefe@exemplo.com"]


@pytest.fixture
def atores(banco):
    chefe = svc_usuarios.resolver_acesso("sub-chefe", "chefe@exemplo.com", "Chefe", GESTORES)
    svc_usuarios.pre_cadastrar(chefe.id, "op@exemplo.com", "Operadora", "operador")
    op = svc_usuarios.resolver_acesso("sub-op", "op@exemplo.com", "Operadora", GESTORES)
    return chefe, op


def contagem(banco, tabela):
    with banco() as conn:
        return conn.execute(f"SELECT count(*) AS n FROM {tabela}").fetchone()["n"]


def esperado_de(op, sessao):
    return svc.resumo(op.id, sessao["id"])["esperado"]


# ---- critérios de aceite

def test_fundo_40_suprimento_10_sangria_5_esperado_45_e_fechar_com_44_da_menos_1(atores):
    _, op = atores
    sessao = svc.abrir(op.id, "40")
    svc.suprimento(op.id, sessao["id"], "10", "Troco para o turno")
    svc.sangria(op.id, sessao["id"], "5", "Pagamento do entregador")
    assert esperado_de(op, sessao) == Decimal("45.00")

    fechada = svc.fechar(op.id, sessao["id"], "44")
    assert fechada["status"] == "fechada"
    assert (fechada["valor_esperado"], fechada["valor_contado"], fechada["diferenca"]) == (
        Decimal("45.00"), Decimal("44.00"), Decimal("-1.00"),
    )
    assert fechada["fechada_por_nome"] == "Operadora" and fechada["fechada_em"] is not None


def test_fechar_com_sobra_registra_diferenca_positiva(atores):
    _, op = atores
    sessao = svc.abrir(op.id, "40")
    assert svc.fechar(op.id, sessao["id"], "42,50")["diferenca"] == Decimal("2.50")


def test_fechar_certo_da_diferenca_zero(atores):
    _, op = atores
    sessao = svc.abrir(op.id, "40")
    assert svc.fechar(op.id, sessao["id"], "40")["diferenca"] == Decimal("0.00")


def test_terminal_aceita_uma_unica_sessao_aberta(atores, banco):
    chefe, op = atores
    svc.abrir(op.id, "40")
    with pytest.raises(RegraDeNegocio, match="Já existe um caixa aberto"):
        svc.abrir(chefe.id, "10")
    assert contagem(banco, "caixa_sessao") == 1


def test_o_banco_barra_a_segunda_sessao_aberta(atores, banco):
    _, op = atores
    svc.abrir(op.id, "0")
    with banco() as conn, pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute("INSERT INTO caixa_sessao (terminal_id, fundo_inicial, aberta_por) SELECT id, 0, %s FROM terminal", (op.id,))


def test_aberturas_simultaneas_resultam_em_uma_sessao(atores, banco):
    chefe, op = atores

    def tentar(ator):
        try:
            svc.abrir(ator.id, "40")
            return "ok"
        except RegraDeNegocio:
            return "recusada"

    with ThreadPoolExecutor(max_workers=4) as pool:
        resultados = list(pool.map(tentar, [chefe, op, chefe, op]))
    assert resultados.count("ok") == 1 and resultados.count("recusada") == 3
    assert contagem(banco, "caixa_sessao") == 1 and contagem(banco, "caixa_movimento") == 1


def test_sessao_fechada_rejeita_movimentos_e_novo_fechamento(atores, banco):
    _, op = atores
    sessao = svc.abrir(op.id, "40")
    svc.fechar(op.id, sessao["id"], "40")
    antes = contagem(banco, "caixa_movimento")
    for acao in (
        lambda: svc.suprimento(op.id, sessao["id"], "10", "tentativa"),
        lambda: svc.sangria(op.id, sessao["id"], "5", "tentativa"),
        lambda: svc.fechar(op.id, sessao["id"], "40"),
    ):
        with pytest.raises(RegraDeNegocio, match="fechado"):
            acao()
    assert contagem(banco, "caixa_movimento") == antes


def test_depois_de_fechar_o_terminal_abre_um_novo_turno(atores):
    chefe, op = atores
    primeira = svc.abrir(op.id, "40")
    svc.fechar(op.id, primeira["id"], "40")
    assert svc.sessao_atual(op.id) is None
    segunda = svc.abrir(chefe.id, "100")
    assert segunda["id"] != primeira["id"] and svc.sessao_atual(op.id)["id"] == segunda["id"]
    assert esperado_de(op, primeira) == Decimal("40.00")  # o turno anterior não mistura com o novo


# ---- abertura

def test_fundo_zero_abre_sem_criar_movimento(atores, banco):
    _, op = atores
    sessao = svc.abrir(op.id, "0")
    assert sessao["fundo_inicial"] == Decimal("0.00")
    assert contagem(banco, "caixa_movimento") == 0
    assert esperado_de(op, sessao) == Decimal("0.00")


def test_fundo_positivo_cria_movimento_de_fundo_inicial(atores):
    _, op = atores
    sessao = svc.abrir(op.id, "40")
    [mov] = svc.resumo(op.id, sessao["id"])["movimentos"]
    assert (mov["tipo"], mov["valor"], mov["responsavel"]) == ("fundo_inicial", Decimal("40.00"), "Operadora")


@pytest.mark.parametrize("fundo", ["-1", "abc", "", None, "99999999999"])
def test_fundo_invalido_nao_abre_o_caixa(atores, banco, fundo):
    _, op = atores
    with pytest.raises(RegraDeNegocio):
        svc.abrir(op.id, fundo)
    assert contagem(banco, "caixa_sessao") == 0


def test_sessao_atual_none_sem_caixa_aberto(atores):
    _, op = atores
    assert svc.sessao_atual(op.id) is None


# ---- suprimento e sangria

def test_suprimento_e_sangria_exigem_motivo_e_valor_positivo(atores, banco):
    _, op = atores
    sessao = svc.abrir(op.id, "40")
    antes = contagem(banco, "caixa_movimento")
    for acao, esperado in (
        (lambda: svc.suprimento(op.id, sessao["id"], "10", "  "), "motivo"),
        (lambda: svc.sangria(op.id, sessao["id"], "5", None), "motivo"),
        (lambda: svc.suprimento(op.id, sessao["id"], "0", "x"), "maior que zero"),
        (lambda: svc.suprimento(op.id, sessao["id"], "-10", "x"), "maior que zero"),
        (lambda: svc.sangria(op.id, sessao["id"], "-5", "x"), "maior que zero"),
        (lambda: svc.sangria(op.id, sessao["id"], "abc", "x"), "reais"),
    ):
        with pytest.raises(RegraDeNegocio, match=esperado):
            acao()
    assert contagem(banco, "caixa_movimento") == antes


def test_sangria_guarda_sinal_negativo_e_registra_usuario_e_motivo(atores):
    chefe, op = atores
    sessao = svc.abrir(op.id, "40")
    svc.sangria(chefe.id, sessao["id"], "5", "Pagamento do entregador")
    sangria = svc.resumo(op.id, sessao["id"])["movimentos"][-1]
    assert (sangria["tipo"], sangria["valor"], sangria["motivo"], sangria["responsavel"]) == (
        "sangria", Decimal("-5.00"), "Pagamento do entregador", "Chefe",
    )


def test_sangria_maior_que_o_esperado_e_recusada(atores):
    _, op = atores
    sessao = svc.abrir(op.id, "40")
    with pytest.raises(RegraDeNegocio, match="maior que o dinheiro esperado"):
        svc.sangria(op.id, sessao["id"], "40,01", "Deposito")
    svc.sangria(op.id, sessao["id"], "40", "Deposito")  # tirar tudo é permitido
    assert esperado_de(op, sessao) == Decimal("0.00")


def test_sangrias_simultaneas_nunca_deixam_a_gaveta_negativa(atores):
    _, op = atores
    sessao = svc.abrir(op.id, "40")

    def tentar(_):
        try:
            svc.sangria(op.id, sessao["id"], "30", "Deposito")
            return "ok"
        except RegraDeNegocio:
            return "recusada"

    with ThreadPoolExecutor(max_workers=4) as pool:
        resultados = list(pool.map(tentar, range(4)))
    assert resultados.count("ok") == 1
    assert esperado_de(op, sessao) == Decimal("10.00")


def test_movimento_de_sessao_inexistente_e_recusado(atores):
    _, op = atores
    with pytest.raises(RegraDeNegocio, match="não encontrada"):
        svc.suprimento(op.id, 999999, "10", "x")
    with pytest.raises(RegraDeNegocio, match="não encontrada"):
        svc.fechar(op.id, 999999, "10")


# ---- contrato de movimentos para a venda (etapa 09)

def movimento_na_transacao(banco, op, sessao_id, *args, **kwargs):
    with banco() as conn:
        return svc.registrar_movimento_na_transacao(conn, op.id, sessao_id, *args, **kwargs)


@pytest.mark.parametrize("tipo, origem, mensagem", [
    ("venda_dinheiro", None, "precisa da venda"),
    ("devolucao_dinheiro", None, "precisa da venda"),
    ("venda_dinheiro", 0, "precisa da venda"),
    ("venda_dinheiro", True, "precisa da venda"),
    ("suprimento", 7, "não tem documento de origem"),
    ("fundo_inicial", 7, "não tem documento de origem"),
    ("outro", None, "inválido"),
])
def test_contrato_valida_tipo_e_origem_antes_de_gravar(atores, banco, tipo, origem, mensagem):
    _, op = atores
    sessao = svc.abrir(op.id, "40")
    with pytest.raises(RegraDeNegocio, match=mensagem):
        movimento_na_transacao(banco, op, sessao["id"], tipo, "10", origem, "motivo")
    assert contagem(banco, "caixa_movimento") == 1  # só o fundo inicial


def test_contrato_sessao_fechada_rejeita_o_movimento(atores, banco):
    _, op = atores
    sessao = svc.abrir(op.id, "40")
    svc.fechar(op.id, sessao["id"], "40")
    with pytest.raises(RegraDeNegocio, match="fechado"):
        movimento_na_transacao(banco, op, sessao["id"], "suprimento", "10", motivo="x")
    with banco() as conn, pytest.raises(RegraDeNegocio, match="fechado"):
        svc.travar_sessao_aberta_na_transacao(conn, sessao["id"])


def test_contrato_aceita_suprimento_dentro_da_transacao_do_chamador_e_desfaz_junto(atores, banco):
    _, op = atores
    sessao = svc.abrir(op.id, "40")

    class Falha(Exception):
        pass

    with pytest.raises(Falha):
        with banco() as conn:
            svc.travar_sessao_aberta_na_transacao(conn, sessao["id"])
            svc.registrar_movimento_na_transacao(conn, op.id, sessao["id"], "suprimento", "10", motivo="x")
            raise Falha  # a operação maior (a venda) falhou depois
    assert esperado_de(op, sessao) == Decimal("40.00")  # o movimento foi desfeito junto

    with banco() as conn:
        svc.registrar_movimento_na_transacao(conn, op.id, sessao["id"], "suprimento", "10", motivo="x")
    assert esperado_de(op, sessao) == Decimal("50.00")


def test_contrato_usa_o_momento_informado(atores, banco):
    _, op = atores
    sessao = svc.abrir(op.id, "40")
    quando = datetime(2026, 11, 20, 22, 30, tzinfo=relogio.FUSO)
    mov = movimento_na_transacao(banco, op, sessao["id"], "suprimento", "10", motivo="x", em=quando)
    assert mov["criado_em"] == quando


# ---- banco: rede de segurança

def test_banco_barra_sinal_incoerente_motivo_ausente_e_valor_zero(atores, banco):
    _, op = atores
    sessao = svc.abrir(op.id, "40")
    invalidos = [
        ("sangria", "5", "motivo"), ("suprimento", "-5", "motivo"), ("fundo_inicial", "-5", None),
        ("devolucao_dinheiro", "5", None), ("venda_dinheiro", "-5", None),
        ("suprimento", "5", None), ("sangria", "-5", "  "), ("suprimento", "0", "motivo"),
    ]
    for tipo, valor, motivo in invalidos:
        with banco() as conn, pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO caixa_movimento (sessao_id, tipo, valor, motivo, criado_por) VALUES (%s, %s, %s, %s, %s)",
                (sessao["id"], tipo, Decimal(valor), motivo, op.id),
            )


def test_banco_barra_movimento_em_sessao_fechada(atores, banco):
    _, op = atores
    sessao = svc.abrir(op.id, "40")
    svc.fechar(op.id, sessao["id"], "40")
    with banco() as conn, pytest.raises(psycopg.errors.CheckViolation, match="não está aberta"):
        conn.execute(
            "INSERT INTO caixa_movimento (sessao_id, tipo, valor, motivo, criado_por) VALUES (%s, 'suprimento', 10, 'x', %s)",
            (sessao["id"], op.id),
        )


def test_banco_nao_deixa_alterar_nem_apagar_movimento_ou_sessao(atores, banco):
    _, op = atores
    sessao = svc.abrir(op.id, "40")
    for consulta in (
        "UPDATE caixa_movimento SET valor = 1",
        "DELETE FROM caixa_movimento",
        "DELETE FROM caixa_sessao",
    ):
        with banco() as conn, pytest.raises(psycopg.errors.CheckViolation, match="não podem ser alterados"):
            conn.execute(consulta)
    svc.fechar(op.id, sessao["id"], "40")
    with banco() as conn, pytest.raises(psycopg.errors.CheckViolation, match="está fechada"):
        conn.execute("UPDATE caixa_sessao SET fundo_inicial = 1")


def test_banco_exige_fechamento_completo_e_coerente(atores, banco):
    _, op = atores
    sessao = svc.abrir(op.id, "40")
    for consulta in (
        "UPDATE caixa_sessao SET status = 'fechada'",
        "UPDATE caixa_sessao SET status = 'fechada', fechada_por = {op}, fechada_em = now(), valor_esperado = 40, valor_contado = 39, diferenca = 5",
        "UPDATE caixa_sessao SET valor_contado = 39",
    ):
        with banco() as conn, pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(consulta.format(op=op.id) + " WHERE id = %s", (sessao["id"],))


# ---- consistência entre fechamento e movimento concorrentes

def test_fechamento_e_suprimentos_simultaneos_nao_deixam_movimento_fora_do_esperado(atores, banco):
    _, op = atores
    sessao = svc.abrir(op.id, "40")

    def agir(n):
        try:
            if n == 3:
                svc.fechar(op.id, sessao["id"], "40")
            else:
                svc.suprimento(op.id, sessao["id"], "10", f"reforço {n}")
        except RegraDeNegocio:
            pass

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(agir, range(6)))
    resumo = svc.resumo(op.id, sessao["id"])
    assert resumo["status"] == "fechada"
    assert resumo["valor_esperado"] == sum(m["valor"] for m in resumo["movimentos"])  # nada ficou de fora


# ---- resumo, histórico, hora

def test_resumo_traz_totais_por_tipo_e_historico_de_sessoes(atores):
    chefe, op = atores
    primeira = svc.abrir(op.id, "40")
    svc.suprimento(op.id, primeira["id"], "10", "Troco")
    svc.sangria(op.id, primeira["id"], "5", "Entregador")
    svc.fechar(op.id, primeira["id"], "44")
    segunda = svc.abrir(chefe.id, "20")

    resumo = svc.resumo(op.id, primeira["id"])
    assert resumo["totais"] == {
        "fundo_inicial": Decimal("40.00"), "suprimento": Decimal("10.00"), "sangria": Decimal("-5.00"),
        "venda_dinheiro": 0, "devolucao_dinheiro": 0,
    }
    assert [m["tipo"] for m in resumo["movimentos"]] == ["fundo_inicial", "suprimento", "sangria"]

    historico = svc.listar_sessoes(op.id)
    assert [s["id"] for s in historico] == [segunda["id"], primeira["id"]]  # mais recente primeiro
    assert historico[0]["status"] == "aberta" and historico[0]["esperado_atual"] == Decimal("20.00")
    assert historico[1]["diferenca"] == Decimal("-1.00")


def test_resumo_de_sessao_inexistente(atores):
    _, op = atores
    with pytest.raises(RegraDeNegocio, match="não encontrada"):
        svc.resumo(op.id, 999999)


def test_eventos_gravam_o_momento_do_relogio_da_loja(atores):
    _, op = atores
    with relogio.congelado(datetime(2026, 11, 20, 8, 0)):
        sessao = svc.abrir(op.id, "40")
    with relogio.congelado(datetime(2026, 11, 20, 18, 30)):
        fechada = svc.fechar(op.id, sessao["id"], "40")
    formato = "%Y-%m-%d %H:%M"
    assert sessao["aberta_em"].astimezone(relogio.FUSO).strftime(formato) == "2026-11-20 08:00"
    assert fechada["fechada_em"].astimezone(relogio.FUSO).strftime(formato) == "2026-11-20 18:30"
    [fundo] = svc.resumo(op.id, sessao["id"])["movimentos"]
    assert fundo["criado_em"] == sessao["aberta_em"]


# ---- autorização

def test_gestor_e_operador_operam_o_caixa(atores):
    chefe, op = atores
    sessao = svc.abrir(op.id, "40")
    svc.suprimento(chefe.id, sessao["id"], "10", "Reforço")
    svc.fechar(chefe.id, sessao["id"], "50")
    assert svc.listar_sessoes(op.id)[0]["diferenca"] == Decimal("0.00")


def test_usuario_inativo_ou_ausente_nao_opera_o_caixa(atores, banco):
    chefe, op = atores
    sessao = svc.abrir(op.id, "40")
    svc_usuarios.definir_status(chefe.id, op.id, "inativo")
    for acao in (
        lambda: svc.abrir(op.id, "10"),
        lambda: svc.suprimento(op.id, sessao["id"], "10", "x"),
        lambda: svc.sangria(op.id, sessao["id"], "5", "x"),
        lambda: svc.fechar(op.id, sessao["id"], "40"),
        lambda: svc.sessao_atual(op.id),
        lambda: svc.resumo(op.id, sessao["id"]),
        lambda: svc.listar_sessoes(op.id),
        lambda: svc.abrir(None, "10"),
    ):
        with pytest.raises(AcessoNegado):
            acao()
    assert svc.resumo(chefe.id, sessao["id"])["esperado"] == Decimal("40.00")
    assert db is not None  # o patch do banco de teste continua valendo


def test_terminal_padrao_ja_vem_cadastrado(atores, banco):
    with banco() as conn:
        terminal = conn.execute("SELECT t.nome, l.nome AS local FROM terminal t JOIN local_estoque l ON l.id = t.local_id").fetchall()
    assert terminal == [{"nome": "Caixa 1", "local": "Loja"}]
