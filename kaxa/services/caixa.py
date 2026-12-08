"""Caixa: sessões (turnos) do terminal único e movimentos físicos da gaveta.

Convenção de serviços do projeto:
- função pública (`abrir`, `suprimento`, `sangria`, `fechar`, consultas): abre a transação, chama
  `permissoes.exigir(Funcao.CAIXA)` e delega;
- função `*_na_transacao`: recebe a transação do chamador, NÃO autoriza e nunca é chamada por página.
  É o contrato que a venda (etapa 09) usa para lançar o dinheiro que entra na gaveta e a devolução
  do cancelamento: o movimento confirma ou desfaz junto com a venda.

Saldo esperado da gaveta = soma dos movimentos com sinal da sessão (fundo, vendas em dinheiro e
suprimentos entram; sangrias e devoluções em dinheiro saem). Pix e cartão não passam pela gaveta.
"""
from kaxa import db, permissoes, relogio, validacao
from kaxa.erros import RegraDeNegocio
from kaxa.permissoes import Funcao
from kaxa.repositories import caixa as repo
from kaxa.services._erros_db import traduzir

# tipo -> (sinal exigido: +1 entra na gaveta, -1 sai, coluna de origem obrigatória ou None)
_TIPOS = {
    "fundo_inicial": (1, None),
    "suprimento": (1, None),
    "sangria": (-1, None),
    "venda_dinheiro": (1, "venda_id"),
    "devolucao_dinheiro": (-1, "venda_cancelamento_id"),
}
# tipos que exigem motivo escrito
_COM_MOTIVO = ("suprimento", "sangria")
ROTULO_TIPO = {
    "fundo_inicial": "Fundo inicial",
    "venda_dinheiro": "Venda em dinheiro",
    "suprimento": "Suprimento",
    "sangria": "Sangria",
    "devolucao_dinheiro": "Devolução em dinheiro",
}


def terminal_padrao_id(conn) -> int:
    return repo.terminal_padrao(conn)["id"]


def _sessao_aberta(conn, sessao_id) -> dict:
    """Trava a sessão e exige que esteja aberta. Sem a trava, o caixa poderia ser fechado entre a
    verificação e o INSERT, e o movimento ficaria fora do valor esperado."""
    if isinstance(sessao_id, bool) or not isinstance(sessao_id, int):
        raise RegraDeNegocio("Sessão de caixa inválida.")
    sessao = repo.travar_sessao(conn, sessao_id)
    if sessao is None:
        raise RegraDeNegocio("Sessão de caixa não encontrada.")
    if sessao["status"] != "aberta":
        raise RegraDeNegocio("O caixa está fechado e não aceita novos movimentos.")
    return sessao


def travar_sessao_aberta_na_transacao(conn, sessao_id: int) -> dict:
    """Primeiro passo da venda e do cancelamento: trava a sessão e exige `aberta`. Mantém a ordem de
    travas do MER (a sessão vem antes de documento, título e saldo) e impede o fechamento no meio da operação."""
    return _sessao_aberta(conn, sessao_id)


def _validar_movimento(tipo, valor, origem_id, motivo) -> tuple:
    """Valida tudo o que não depende do banco. Devolve (valor com sinal, coluna de origem ou None, motivo)."""
    if tipo not in _TIPOS:
        raise RegraDeNegocio("Tipo de movimento de caixa inválido.")
    sinal, coluna = _TIPOS[tipo]
    absoluto = validacao.dinheiro(valor, "o valor do movimento")  # positivo: o sinal vem do tipo
    if coluna is None:
        if origem_id is not None:
            raise RegraDeNegocio("Este tipo de movimento não tem documento de origem.")
    elif isinstance(origem_id, bool) or not isinstance(origem_id, int) or origem_id <= 0:
        raise RegraDeNegocio("Todo movimento de venda precisa da venda ou do cancelamento de origem.")
    if tipo in _COM_MOTIVO:
        motivo = validacao.texto_obrigatorio(motivo, "o motivo", 200)
    else:
        motivo = validacao.texto_opcional(motivo, "o motivo", 200)
    return sinal * absoluto, coluna, motivo


def registrar_movimento_na_transacao(
    conn, ator_id: int, sessao_id: int, tipo: str, valor, origem_id: int | None = None,
    motivo: str | None = None, em=None,
) -> dict:
    """Lança um movimento na sessão aberta, na transação do chamador.

    `valor` é sempre positivo: o sinal vem do `tipo` (`sangria` e `devolucao_dinheiro` saem da gaveta).
    `venda_dinheiro` exige `origem_id` = id da venda; `devolucao_dinheiro`, o id do cancelamento.
    Sessão fechada lança RegraDeNegocio sem gravar nada: o chamador deixa a exceção subir e a
    transação inteira é desfeita. `em` é o momento do evento; sem ele vale `relogio.agora()`.
    """
    assinado, coluna, motivo = _validar_movimento(tipo, valor, origem_id, motivo)
    _sessao_aberta(conn, sessao_id)
    if tipo == "sangria":
        disponivel = repo.esperado(conn, sessao_id)
        if -assinado > disponivel:
            raise RegraDeNegocio(f"A sangria é maior que o dinheiro esperado na gaveta ({_brl(disponivel)}).")
    dados = {
        "sessao_id": sessao_id, "tipo": tipo, "valor": assinado, "motivo": motivo,
        "criado_por": ator_id, "criado_em": em or relogio.agora(),
    }
    if coluna is not None:
        dados[coluna] = origem_id
    return repo.inserir_movimento(conn, dados)


def _brl(valor) -> str:
    texto = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {texto}"


# ---- abertura, suprimento, sangria e fechamento

def abrir(ator_id: int, fundo_inicial) -> dict:
    """Abre o caixa do terminal com o fundo inicial (zero é aceito: nesse caso nenhum movimento é criado).

    O terminal aceita uma única sessão aberta. Devolve a sessão com `esperado_atual`."""
    fundo = validacao.dinheiro(fundo_inicial, "o fundo inicial", permitir_zero=True)
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CAIXA)
        terminal_id = terminal_padrao_id(conn)
        if repo.aberta_do_terminal(conn, terminal_id) is not None:
            raise RegraDeNegocio("Já existe um caixa aberto neste terminal. Feche-o antes de abrir outro.")
        em = relogio.agora()
        with traduzir({"caixa_sessao_aberta_uk": "Já existe um caixa aberto neste terminal. Feche-o antes de abrir outro."}):
            sessao = repo.criar_sessao(conn, terminal_id, fundo, ator_id, em)
        if fundo > 0:
            registrar_movimento_na_transacao(conn, ator_id, sessao["id"], "fundo_inicial", fundo, em=em)
        return repo.com_nomes(conn, sessao["id"])


def suprimento(ator_id: int, sessao_id: int, valor, motivo) -> dict:
    """Dinheiro colocado na gaveta durante o turno, com motivo."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CAIXA)
        return registrar_movimento_na_transacao(conn, ator_id, sessao_id, "suprimento", valor, motivo=motivo)


def sangria(ator_id: int, sessao_id: int, valor, motivo) -> dict:
    """Dinheiro retirado da gaveta durante o turno, com motivo. Não pode passar do que se espera na gaveta."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CAIXA)
        return registrar_movimento_na_transacao(conn, ator_id, sessao_id, "sangria", valor, motivo=motivo)


def fechar(ator_id: int, sessao_id: int, valor_contado) -> dict:
    """Fecha a sessão: calcula o esperado, grava o valor contado, a diferença (contado − esperado),
    o usuário e o momento. Estado final: sessão fechada não aceita novos movimentos nem novo fechamento."""
    contado = validacao.dinheiro(valor_contado, "o valor contado", permitir_zero=True)
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CAIXA)
        _sessao_aberta(conn, sessao_id)
        esperado = repo.esperado(conn, sessao_id)
        repo.marcar_fechada(conn, sessao_id, ator_id, relogio.agora(), esperado, contado, contado - esperado)
        return repo.com_nomes(conn, sessao_id)


# ---- consultas

def sessao_atual(ator_id: int) -> dict | None:
    """A sessão aberta do terminal, com o esperado do momento, ou None se o caixa está fechado."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CAIXA)
        return repo.aberta_do_terminal(conn, terminal_padrao_id(conn))


def resumo(ator_id: int, sessao_id: int) -> dict:
    """A sessão com seus movimentos e os totais por tipo. `esperado` é o saldo esperado da gaveta."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CAIXA)
        sessao = repo.com_nomes(conn, sessao_id)
        if sessao is None:
            raise RegraDeNegocio("Sessão de caixa não encontrada.")
        totais = repo.totais_por_tipo(conn, sessao_id)
        sessao["movimentos"] = repo.movimentos(conn, sessao_id)
        sessao["totais"] = {tipo: totais.get(tipo, 0) for tipo in _TIPOS}
        sessao["esperado"] = sessao["esperado_atual"]
        return sessao


def listar_sessoes(ator_id: int, limite: int = 50) -> list[dict]:
    """Sessões da mais recente para a mais antiga."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CAIXA)
        return repo.listar_sessoes(conn, limite)
