"""Página de entrada: única visível para visitantes."""
from kaxa import auth, ui

ui.mostrar_entrada(conta_invalida=auth.esta_logado())
