"""Identidade visual do Kaxa: CSS global, logo e componentes visuais pequenos.

Cores e formas vêm da logo: grafite, verde-lima e cantos arredondados. O CSS mira `data-testid` e as
classes `st-key-*` que o Streamlit gera para `st.container(key=...)`; se uma versão nova mudar esses
nomes, a tela continua funcionando, só perde o acabamento.
"""
from pathlib import Path

import streamlit as st

ASSETS = Path(__file__).resolve().parent.parent / "assets"
LOGO = str(ASSETS / "logo-kaxa.png")            # "ka" branco: para fundo escuro (lateral e entrada)
LOGO_CLARO = str(ASSETS / "logo-kaxa-claro.png")  # "ka" grafite: para fundo claro
ICONE = str(ASSETS / "icone-kaxa.png")          # só o X verde

CSS = """
@import url("https://fonts.googleapis.com/css2?family=Nunito:wght@400;600;700;800&family=Fredoka:wght@500;600;700&display=swap");
:root {
  --kx-grafite: #14181F; --kx-grafite-2: #1E252F; --kx-grafite-3: #2A323E;
  --kx-lima: #A0D232; --kx-lima-forte: #86B71E; --kx-lima-escuro: #4C7A0F; --kx-lima-claro: #EAF5C9;
  --kx-fundo: #F3F5EE; --kx-borda: #D3DBC4;
  --kx-sombra: 0 1px 2px rgba(20,24,31,.06), 0 6px 18px rgba(20,24,31,.06);
}

/* ---------- estrutura */
[data-testid="stMainBlockContainer"] { max-width: 1180px; padding-top: 2.2rem; }
[data-testid="stAppViewContainer"] {
  background:
    radial-gradient(1100px 380px at 100% -10%, rgba(160,210,50,.14), transparent 60%),
    var(--kx-fundo);
}
[data-testid="stHeader"] { background: transparent; }
*, *::before, *::after { font-variant-numeric: tabular-nums; }

/* ---------- títulos */
h1, h2, h3, h4, h5 { font-family: "Fredoka", "Nunito", sans-serif !important; letter-spacing: -.01em; }
h1 { font-weight: 600 !important; font-size: 2.3rem !important; padding-bottom: .9rem !important; position: relative; }
h1::after {
  content: ""; position: absolute; left: 0; bottom: .35rem; width: 56px; height: 6px;
  border-radius: 6px; background: var(--kx-lima);
}
h5, [data-testid="stMarkdownContainer"] h5 { font-weight: 600 !important; }
[data-testid="stCaptionContainer"] { color: #5B6574; }

/* ---------- lateral */
[data-testid="stSidebar"] { border-right: 1px solid var(--kx-grafite-3); }
[data-testid="stSidebar"] [data-testid="stSidebarHeader"] { padding: 1.4rem 1.2rem .6rem; }
[data-testid="stSidebar"] [data-testid="stLogo"] { height: 2.6rem; }
[data-testid="stSidebarNavSeparator"] { display: none; }
[data-testid="stNavSectionHeader"] {
  color: #7F8B9B !important; font-size: .72rem !important; font-weight: 800 !important;
  letter-spacing: .12em; text-transform: uppercase; margin-top: .8rem;
}
[data-testid="stSidebarNavLink"] {
  border-radius: 12px !important; padding: .55rem .8rem !important; margin: 2px .2rem;
  transition: background .15s, transform .15s;
}
[data-testid="stSidebarNavLink"]:hover { background: var(--kx-grafite-2) !important; transform: translateX(2px); }
[data-testid="stSidebarNavLink"][aria-current="page"] {
  background: rgba(160,210,50,.16) !important; box-shadow: inset 3px 0 0 var(--kx-lima);
}
[data-testid="stSidebarNavLink"][aria-current="page"] span { color: var(--kx-lima) !important; font-weight: 800; }
.st-key-chip_usuario {
  margin-top: 1.2rem; padding: .8rem .9rem; border-radius: 14px;
  background: var(--kx-grafite-2); border: 1px solid var(--kx-grafite-3);
}
.st-key-chip_usuario p { margin: 0; line-height: 1.25; }
.st-key-chip_usuario [data-testid="stPageLink-NavLink"] { padding: 0; background: transparent !important; }
.st-key-chip_usuario [data-testid="stPageLink-NavLink"] p { font-weight: 800; font-size: 1rem; }
.st-key-chip_usuario [data-testid="stPageLink-NavLink"]:hover p { color: var(--kx-lima); }
.st-key-chip_usuario:hover { border-color: var(--kx-lima-escuro); }
[data-testid="stSidebarNavLink"][href$="/perfil"] { display: none; }  /* a página abre pelo cartão do usuário */
.kx-perfil {
  display: inline-block; margin-top: .35rem; padding: .1rem .55rem; border-radius: 999px;
  font-size: .68rem; font-weight: 800; letter-spacing: .08em; text-transform: uppercase;
  background: rgba(160,210,50,.18); color: var(--kx-lima);
}

/* ---------- botões */
.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] > button {
  font-weight: 700; border: 1.5px solid var(--kx-borda); background: #fff; color: var(--kx-grafite);
  transition: transform .12s, box-shadow .12s, background .12s, border-color .12s;
}
.stButton > button:hover, [data-testid="stFormSubmitButton"] > button:hover {
  border-color: var(--kx-lima-forte); color: var(--kx-lima-escuro); transform: translateY(-1px);
  box-shadow: 0 4px 12px rgba(20,24,31,.08);
}
.stButton > button:active { transform: translateY(0); }
.stButton > button[kind="primary"], [data-testid="stFormSubmitButton"] > button[kind="primaryFormSubmit"] {
  background: var(--kx-lima); border-color: var(--kx-lima); color: var(--kx-grafite); font-weight: 800;
  box-shadow: 0 3px 0 var(--kx-lima-escuro), 0 8px 18px rgba(134,183,30,.28);
}
.stButton > button[kind="primary"]:hover { background: #B2E044; border-color: #B2E044; color: var(--kx-grafite); transform: translateY(-1px); }
.stButton > button[kind="primary"]:active { box-shadow: 0 1px 0 var(--kx-lima-escuro); transform: translateY(2px); }
.stButton > button:disabled { opacity: .45; box-shadow: none; transform: none; }

/* ---------- campos */
[data-testid="stTextInput"] div:has(> input), [data-testid="stNumberInputContainer"],
[data-testid="stSelectbox"] div:has(> input), [data-testid="stSelectbox"] [role="combobox"],
[data-testid="stDateInput"] div:has(> input), [data-testid="stTextArea"] div:has(> textarea) {
  background: #fff !important; border-color: var(--kx-borda) !important; border-radius: 12px !important;
}
[data-testid="stTextInput"] div:has(> input):focus-within, [data-testid="stNumberInputContainer"]:focus-within,
[data-testid="stSelectbox"] div:has(> input):focus-within {
  border-color: var(--kx-lima-forte) !important; box-shadow: 0 0 0 3px rgba(160,210,50,.35) !important;
}
[data-testid="stNumberInputContainer"] button { background: transparent !important; }
[data-testid="stWidgetLabel"] p { font-weight: 700; color: #2B3340; }

/* ---------- abas */
[data-testid="stTabs"] [role="tablist"] { gap: .3rem; border-bottom: 2px solid var(--kx-borda); }
[data-testid="stTab"] { height: 2.9rem; padding: 0 1.1rem; border-radius: 12px 12px 0 0; font-weight: 700; }
[data-testid="stTab"][aria-selected="true"], [data-testid="stTab"][aria-selected="true"] * {
  color: var(--kx-lima-escuro) !important; font-weight: 800 !important;
}
[data-testid="stTab"][aria-selected="true"] { background: var(--kx-lima-claro); box-shadow: inset 0 -4px 0 var(--kx-lima-forte); }

/* ---------- cartões, métricas, tabelas, avisos */
[data-testid="stMetric"] {
  background: #fff; border: 1px solid var(--kx-borda); border-radius: 16px; padding: .9rem 1.1rem;
  box-shadow: var(--kx-sombra); border-left: 5px solid var(--kx-lima);
}
[data-testid="stMetricLabel"] p { font-weight: 800; color: #5B6574; text-transform: uppercase; font-size: .72rem; letter-spacing: .08em; }
[data-testid="stMetricValue"] { font-family: "Fredoka", sans-serif; font-weight: 600; }
[data-testid="stVerticalBlockBorderWrapper"]:has(> [data-testid="stVerticalBlock"]), [data-testid="stExpander"] {
  border-radius: 18px !important; background: #fff; border-color: var(--kx-borda) !important; box-shadow: var(--kx-sombra);
}
.kx-cupom-total {
  display: flex; justify-content: space-between; align-items: baseline; margin: .6rem 0 .4rem; padding: .7rem 1rem;
  border-radius: 14px; background: var(--kx-grafite); color: #fff;
}
.kx-cupom-total span { color: var(--kx-lima); font-weight: 800; letter-spacing: .1em; text-transform: uppercase; font-size: .78rem; }
.kx-cupom-total b { font-family: "Fredoka"; font-weight: 600; font-size: 1.9rem; }
[class*="st-key-lista_"] {
  background: #fff; border: 1px solid var(--kx-borda); border-radius: 16px; box-shadow: var(--kx-sombra); padding: .3rem 1rem .6rem;
}
[class*="st-key-lista_"] [data-testid="stHorizontalBlock"] { border-bottom: 1px solid #E6EBDD; padding: .25rem 0; }
[class*="st-key-lista_"] [data-testid="stHorizontalBlock"]:last-child { border-bottom: 0; }
.kx-nowrap { white-space: nowrap; }
.kx-th { font-size: .7rem; font-weight: 800; letter-spacing: .1em; text-transform: uppercase; color: #5B6574; }
[data-testid="stDataFrame"] { border-radius: 14px; overflow: hidden; border: 1px solid var(--kx-borda); box-shadow: var(--kx-sombra); }
[data-testid="stAlert"] { border-radius: 14px; border: 1px solid rgba(20,24,31,.06); }

/* ---------- balcão (PDV) */
.st-key-busca_pdv, .st-key-carrinho_pdv, .st-key-resultados_pdv, .st-key-novo_documento {
  background: #fff; border: 1px solid var(--kx-borda); border-radius: 18px; padding: 1rem 1.2rem; box-shadow: var(--kx-sombra);
}
.st-key-carrinho_pdv { min-height: 220px; }
.kx-cab-carrinho {
  display: grid; grid-template-columns: 4fr 2fr 2fr 1fr; gap: 1rem; padding: 0 .2rem .5rem;
  border-bottom: 2px solid var(--kx-grafite); font-size: .7rem; font-weight: 800; letter-spacing: .1em;
  text-transform: uppercase; color: #5B6574;
}
.kx-cab-carrinho span:nth-child(n+2) { text-align: left; }
.kx-vazio {
  display: flex; flex-direction: column; align-items: center; gap: .4rem; padding: 2.2rem 1rem;
  color: #7A8494; text-align: center; font-weight: 600;
}
.kx-vazio b { font-family: "Fredoka"; font-size: 1.15rem; color: #3A4352; }
.kx-codigo {
  display: inline-block; padding: 0 .45rem; border-radius: 6px; background: var(--kx-grafite); color: var(--kx-lima);
  font-size: .72rem; font-weight: 800; letter-spacing: .04em; margin-right: .4rem;
}
.kx-preco { font-family: "Fredoka"; font-weight: 600; font-size: 1.05rem; }
.kx-sem-estoque { color: #C0392B; font-weight: 800; }

/* painel do total: o "visor" do caixa */
.st-key-total_pdv {
  background: linear-gradient(160deg, var(--kx-grafite-2), var(--kx-grafite)); border-radius: 22px; padding: 1.1rem 1.3rem 1.2rem;
  box-shadow: 0 14px 30px rgba(20,24,31,.28), inset 0 0 0 1px var(--kx-grafite-3); position: relative; overflow: hidden;
}
.st-key-total_pdv::before {
  content: ""; position: absolute; right: -40px; top: -40px; width: 150px; height: 150px; border-radius: 50%;
  background: radial-gradient(circle, rgba(160,210,50,.35), transparent 70%);
}
.st-key-total_pdv [data-testid="stMetric"] { background: transparent; border: 0; box-shadow: none; padding: 0; }
.st-key-total_pdv [data-testid="stMetricLabel"] p { color: var(--kx-lima); font-size: .78rem; }
.st-key-total_pdv [data-testid="stMetricValue"] { color: #fff; font-size: 3.4rem; line-height: 1.05; font-weight: 600; }
.st-key-total_pdv .kx-resumo { color: #A9B4C2; font-weight: 700; font-size: .85rem; margin-top: .2rem; }
.st-key-total_pdv .kx-resumo b { color: #fff; }
.st-key-troco_pdv [data-testid="stMetric"] { background: var(--kx-lima-claro); border-color: var(--kx-lima); }
.st-key-troco_pdv [data-testid="stMetricValue"] { color: var(--kx-lima-escuro); font-size: 2.4rem; }
.st-key-pagamento_pdv {
  background: #fff; border: 1px solid var(--kx-borda); border-radius: 18px; padding: 1rem 1.2rem; box-shadow: var(--kx-sombra);
}

[class*="st-key-finalizar"] button, [class*="st-key-conv_"] button[kind="primary"] { width: 100%; height: 3.4rem; font-size: 1.15rem; }

/* ---------- entrada */
.st-key-hero {
  max-width: 520px; margin: 7vh auto 0; padding: 2.6rem 2.4rem 2.2rem; border-radius: 28px; text-align: center;
  background:
    radial-gradient(420px 260px at 100% 0%, rgba(160,210,50,.30), transparent 65%),
    radial-gradient(320px 220px at 0% 100%, rgba(160,210,50,.14), transparent 70%),
    linear-gradient(165deg, var(--kx-grafite-2), var(--kx-grafite));
  box-shadow: 0 30px 60px rgba(20,24,31,.32), inset 0 0 0 1px var(--kx-grafite-3);
  animation: kx-sobe .6s cubic-bezier(.2,.8,.2,1) both;
}
.st-key-hero { align-items: stretch !important; }
.st-key-hero > [data-testid="stElementContainer"] { width: 100% !important; }
.st-key-hero [data-testid="stFullScreenFrame"], .st-key-hero [data-testid="stFullScreenFrame"] > div {
  width: 100% !important; display: flex; justify-content: center;
}
.st-key-hero button[kind="primary"] { width: 100% !important; }
.st-key-hero [data-testid="stElementToolbar"] { display: none; }
.st-key-hero h1::after { display: none; }
.st-key-hero p, .st-key-hero [data-testid="stCaptionContainer"] { color: #B4BECB; }
.st-key-hero .stButton, .st-key-hero [data-testid="stButton"] { width: 100%; }
.st-key-hero .stButton > button, .st-key-hero [data-testid="stButton"] > button { width: 100%; height: 3.2rem; font-size: 1.05rem; }
.st-key-hero button p { color: var(--kx-grafite) !important; font-weight: 800; }
.st-key-hero [data-testid="stImage"], .st-key-hero [data-testid="stElementContainer"]:has(img) { display: flex; justify-content: center; }
.st-key-hero [data-testid="stAlert"] { text-align: left; }
.st-key-hero [data-testid="stCaptionContainer"] { text-align: center; }
.st-key-hero img { margin: 0 auto; }
.kx-lema { color: #DCE3EC; font-family: "Fredoka"; font-size: 1.15rem; margin: .9rem 0 1.5rem; }
.kx-lema b { color: var(--kx-lima); font-weight: 600; }
@keyframes kx-sobe { from { opacity: 0; transform: translateY(14px); } to { opacity: 1; transform: none; } }
@media (prefers-reduced-motion: reduce) { .st-key-hero { animation: none; } * { transition: none !important; } }
"""


def aplicar() -> None:
    """Injeta o CSS global. Chamado uma vez por execução, em app.py, antes da navegação."""
    st.html(f"<style>{CSS}</style>")


def lateral(usuario, pagina_perfil) -> None:
    """Logo no topo da lateral (ícone quando recolhida) e o cartão de quem está logado, no fim.
    O nome no cartão é o link para a página "Meu perfil"."""
    st.logo(LOGO, icon_image=ICONE, size="large")
    with st.sidebar.container(key="chip_usuario"):
        st.page_link(pagina_perfil, label=usuario.nome, icon=":material/account_circle:", help="Ver meu perfil")
        st.html(f'<span class="kx-perfil">{usuario.perfil}</span>')
