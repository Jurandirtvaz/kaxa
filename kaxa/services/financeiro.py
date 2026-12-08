"""Títulos financeiros (contas a pagar e a receber), só gestor nas funções públicas.

Funções `*_na_transacao` são internas: compra e venda as chamam na própria transação (já autorizada).
As públicas servem às telas do financeiro: painel, pendências, baixa manual, lançamento avulso, fluxo
realizado e categorias.

Dependência em um sentido só: compras e vendas chamam este serviço; ele não importa nenhum dos dois.
"""
from datetime import datetime, time, timedelta
from decimal import Decimal

from kaxa import db, permissoes, relogio, validacao
from kaxa.erros import RegraDeNegocio
from kaxa.permissoes import Funcao
from kaxa.repositories import financeiro as repo
from kaxa.repositories import parceiros as repo_parceiros
from kaxa.services._erros_db import traduzir

TIPOS = ("pagar", "receber")
STATUS = ("aberto", "liquidado", "cancelado", "estornado")

CATEGORIA_COMPRA = "Compra de mercadorias"
CATEGORIA_VENDA = "Venda de mercadorias"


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


# ---- funções públicas (etapa 10)

def _tipo(tipo, obrigatorio: bool = True):
    if tipo is None and not obrigatorio:
        return None
    if tipo not in TIPOS:
        raise RegraDeNegocio("Tipo inválido: use pagar ou receber.")
    return tipo


def _titulo_travado(conn, titulo_id: int) -> dict:
    titulo = repo.travar_titulo(conn, titulo_id)
    if titulo is None:
        raise RegraDeNegocio("Título não encontrado.")
    return titulo


def painel(ator_id: int) -> dict:
    """Total a pagar e a receber (com o vencido), agrupados por fornecedor e por cliente.
    Pedido de compra ainda não recebido vem à parte: não é dívida."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.FINANCEIRO)
        hoje = relogio.hoje()
        zero = {"qtd": 0, "total": Decimal("0"), "qtd_vencidos": 0, "vencido": Decimal("0")}
        totais = {"pagar": dict(zero), "receber": dict(zero)}
        for linha in repo.totais_abertos(conn, hoje):
            totais[linha["tipo"]] = linha
        return {
            "hoje": hoje,
            "pagar": totais["pagar"],
            "receber": totais["receber"],
            "por_fornecedor": repo.abertos_por_parceiro(conn, hoje, "pagar"),
            "por_cliente": repo.abertos_por_parceiro(conn, hoje, "receber"),
            "pedidos_abertos": repo.pedidos_abertos(conn),
        }


def listar_titulos(
    ator_id: int, tipo: str | None = None, status: str | None = None, fornecedor_id: int | None = None,
    cliente_id: int | None = None, so_vencidos: bool = False, limite: int = 300,
) -> list[dict]:
    """Abertos primeiro, do vencimento mais antigo ao mais novo."""
    _tipo(tipo, obrigatorio=False)
    if status is not None and status not in STATUS:
        raise RegraDeNegocio("Situação de título inválida.")
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.FINANCEIRO)
        return repo.listar_titulos(conn, relogio.hoje(), tipo, status, fornecedor_id, cliente_id, so_vencidos, limite)


def obter_titulo(ator_id: int, titulo_id: int) -> dict:
    """Título com categoria, parceiro, origem (compra, venda ou avulso) e a trilha de baixas e estornos."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.FINANCEIRO)
        titulo = repo.titulo_com_nomes(conn, titulo_id, relogio.hoje())
        if titulo is None:
            raise RegraDeNegocio("Título não encontrado.")
        titulo["baixas"] = repo.baixas_do_titulo(conn, titulo_id)
        return titulo


def quitar(ator_id: int, titulo_id: int, observacao=None) -> dict:
    """Baixa manual integral: pagar a conta ou receber o valor (ex.: liquidação do cartão).
    Repetir a chamada não duplica nada: o título já liquidado é recusado."""
    obs = validacao.texto_opcional(observacao, "a observação", 200)
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.FINANCEIRO)
        titulo = _titulo_travado(conn, titulo_id)
        return quitar_na_transacao(conn, ator_id, titulo, observacao=obs)


def lancar_avulso(
    ator_id: int, tipo: str, categoria_id: int, descricao, valor, vencimento,
    fornecedor_id: int | None = None, cliente_id: int | None = None, ja_liquidado: bool = False,
) -> dict:
    """Despesa (pagar) ou receita (receber) sem compra nem venda. `ja_liquidado` grava a baixa de hoje."""
    _tipo(tipo)
    descricao = validacao.texto_obrigatorio(descricao, "a descrição", 160)
    valor = validacao.dinheiro(valor, "o valor")
    venc = validacao.data(vencimento, "o vencimento")
    if tipo == "pagar" and cliente_id is not None:
        raise RegraDeNegocio("Conta a pagar não leva cliente.")
    if tipo == "receber" and fornecedor_id is not None:
        raise RegraDeNegocio("Conta a receber não leva fornecedor.")
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.FINANCEIRO)
        categoria = repo.categoria_por_id(conn, categoria_id)
        if categoria is None or categoria["tipo"] != tipo:
            raise RegraDeNegocio("Escolha uma categoria do mesmo tipo do lançamento.")
        if not categoria["ativo"]:
            raise RegraDeNegocio("A categoria está inativa.")
        if categoria["nome"] in (CATEGORIA_COMPRA, CATEGORIA_VENDA):
            raise RegraDeNegocio("Esta categoria nasce da compra ou da venda, não de lançamento avulso.")
        for papel, tabela, parceiro_id in (("fornecedor", "fornecedor", fornecedor_id), ("cliente", "cliente", cliente_id)):
            if parceiro_id is not None:
                parceiro = repo_parceiros.por_id(conn, tabela, parceiro_id)
                if parceiro is None or not parceiro["ativo"]:
                    raise RegraDeNegocio(f"Escolha um {papel} ativo.")
        em = relogio.agora()
        titulo = repo.criar_titulo(conn, {
            "tipo": tipo, "categoria_financeira_id": categoria_id, "descricao": descricao, "valor": valor,
            "vencimento": venc, "fornecedor_id": fornecedor_id, "cliente_id": cliente_id,
            "criado_por": ator_id, "criado_em": em,
        })
        if ja_liquidado:
            titulo = quitar_na_transacao(conn, ator_id, titulo, em=em, observacao="Lançado já liquidado")
        return titulo


def cancelar_avulso(ator_id: int, titulo_id: int) -> dict:
    """Cancela lançamento avulso ainda aberto. Título de compra ou venda segue o documento de origem."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.FINANCEIRO)
        titulo = _titulo_travado(conn, titulo_id)
        if titulo["compra_id"] is not None or titulo["venda_id"] is not None:
            raise RegraDeNegocio("Título de compra ou venda não se cancela aqui: cancele o documento de origem.")
        return cancelar_na_transacao(conn, titulo)


def _intervalo(inicio, fim) -> tuple:
    ini = fim_ = None
    if inicio is not None:
        ini = datetime.combine(validacao.data(inicio, "a data inicial"), time.min, relogio.FUSO)
    if fim is not None:
        fim_ = datetime.combine(validacao.data(fim, "a data final") + timedelta(days=1), time.min, relogio.FUSO)
    if ini is not None and fim_ is not None and ini >= fim_:
        raise RegraDeNegocio("A data inicial não pode ser depois da final.")
    return ini, fim_


def fluxo_realizado(ator_id: int, inicio=None, fim=None) -> dict:
    """Caixa realizado por data de baixa (não de vencimento nem de emissão). Entrada = receber baixado;
    saída = pagar baixado; estorno inverte o sinal. Cartão pendente e título aberto não entram.
    Fundo inicial, suprimento e sangria da gaveta não são título e ficam de fora."""
    ini, fim_ = _intervalo(inicio, fim)
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.FINANCEIRO)
        linhas = repo.fluxo_realizado(conn, ini, fim_)
    entradas = sum((l["valor_assinado"] for l in linhas if l["valor_assinado"] > 0), Decimal("0"))
    saidas = sum((-l["valor_assinado"] for l in linhas if l["valor_assinado"] < 0), Decimal("0"))
    por_dia: dict = {}
    for l in linhas:
        dia = l["ocorrido_em"].astimezone(relogio.FUSO).date()
        d = por_dia.setdefault(dia, {"dia": dia, "entradas": Decimal("0"), "saidas": Decimal("0")})
        if l["valor_assinado"] > 0:
            d["entradas"] += l["valor_assinado"]
        else:
            d["saidas"] += -l["valor_assinado"]
    dias = [{**d, "saldo": d["entradas"] - d["saidas"]} for _, d in sorted(por_dia.items(), reverse=True)]
    return {"linhas": linhas, "entradas": entradas, "saidas": saidas, "saldo": entradas - saidas, "por_dia": dias}


def listar_categorias(ator_id: int, tipo: str | None = None, incluir_inativas: bool = False) -> list[dict]:
    _tipo(tipo, obrigatorio=False)
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.FINANCEIRO)
        return repo.listar_categorias(conn, tipo, incluir_inativas)


def criar_categoria(ator_id: int, nome, tipo: str) -> dict:
    _tipo(tipo)
    nome = validacao.nome(nome, "o nome da categoria", 60)
    with db.transacao() as conn, traduzir({"categoria_financeira_nome_uk": "Já existe uma categoria financeira com este nome."}):
        permissoes.exigir(conn, ator_id, Funcao.FINANCEIRO)
        return repo.criar_categoria(conn, nome, tipo)


def definir_categoria_ativa(ator_id: int, categoria_id: int, ativo: bool) -> dict:
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.FINANCEIRO)
        categoria = repo.categoria_por_id(conn, categoria_id)
        if categoria is None:
            raise RegraDeNegocio("Categoria não encontrada.")
        if not ativo and categoria["nome"] in (CATEGORIA_COMPRA, CATEGORIA_VENDA):
            raise RegraDeNegocio("Esta categoria é usada pelo sistema e não pode ser inativada.")
        return repo.definir_categoria_ativa(conn, categoria_id, ativo)
