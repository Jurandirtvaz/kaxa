from pathlib import Path

import streamlit as st
from streamlit.testing.v1 import AppTest

from kaxa import tema

RAIZ = Path(__file__).resolve().parent.parent


def test_logo_e_icone_existem():
    for caminho in (tema.LOGO, tema.LOGO_CLARO, tema.ICONE):
        assert Path(caminho).is_file()


def test_css_traz_as_classes_usadas_pelas_telas():
    for classe in ("st-key-total_pdv", "st-key-carrinho_pdv", "st-key-hero", "st-key-chip_usuario", "kx-cupom-total"):
        assert classe in tema.CSS


def test_entrada_mostra_o_botao_de_login_dentro_do_cartao(monkeypatch):
    monkeypatch.setattr(st, "user", {"is_logged_in": False})
    at = AppTest.from_file(str(RAIZ / "paginas" / "entrada.py"), default_timeout=30).run()
    assert not at.exception
    assert "Entrar com Google" in [b.label for b in at.button]


def test_perfil_abre_pelo_cartao_do_usuario_e_sai_do_menu():
    app = (RAIZ / "app.py").read_text(encoding="utf-8")
    assert 'title="Meu perfil", url_path="perfil"' in app
    # o page_link do cartão só enxerga páginas já registradas: a lateral vem depois do st.navigation
    assert app.index("st.navigation(") < app.index("tema.lateral(")
    assert 'href$="/perfil"' in tema.CSS  # a entrada some do menu lateral
