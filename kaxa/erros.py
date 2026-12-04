"""Erros de domínio que a interface pode mostrar ao usuário."""


class AcessoNegado(Exception):
    """Usuário sem cadastro ativo ou sem perfil para a função."""


class RegraDeNegocio(Exception):
    """Operação recusada por violar uma regra do negócio."""
