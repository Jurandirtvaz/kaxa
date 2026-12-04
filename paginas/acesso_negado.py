"""Conta Google válida, mas sem cadastro ativo."""
from kaxa import auth, ui
from kaxa.erros import AcessoNegado

ident = auth.exigir_login()
try:
    usuario = auth.usuario_atual()
    motivo = ui.motivo_status(usuario.status)
except AcessoNegado as erro:
    motivo = str(erro)
ui.mostrar_acesso_negado(ident, motivo)
