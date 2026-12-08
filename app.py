import psycopg
import streamlit as st

from kaxa import auth, tema
from kaxa.erros import AcessoNegado
from kaxa.permissoes import Funcao, perfil_pode

st.set_page_config(page_title="Kaxa", page_icon=tema.ICONE, layout="wide")
tema.aplicar()

# Navegação montada a cada execução a partir do cadastro no banco. Páginas fora da lista
# não são alcançáveis por URL; mesmo assim cada página chama auth.exigir_acesso().
ident = auth.identidade()
usuario = None
if ident is not None:
    try:
        usuario = auth.usuario_atual()
    except AcessoNegado:
        usuario = None  # e-mail vinculado a outra conta Google
    except psycopg.Error as erro:
        st.error(f"Banco indisponível: {erro}")
        st.stop()

if ident is None:
    paginas = [st.Page("paginas/entrada.py", title="Entrada", default=True)]
elif usuario is None or not usuario.ativo:
    paginas = [st.Page("paginas/acesso_negado.py", title="Acesso negado", default=True)]
else:
    # "Meu perfil" não aparece no menu: abre pelo cartão do usuário, no fim da lateral (tema.lateral).
    pagina_perfil = st.Page("paginas/identificacao.py", title="Meu perfil", url_path="perfil")
    paginas = {"": [pagina_perfil]}
    if perfil_pode(usuario.perfil, Funcao.CADASTROS):
        paginas["Cadastros"] = [
            st.Page("paginas/cadastros_produtos.py", title="Produtos"),
            st.Page("paginas/cadastros_categorias.py", title="Categorias"),
            st.Page("paginas/cadastros_fornecedores.py", title="Fornecedores"),
            st.Page("paginas/cadastros_clientes.py", title="Clientes"),
        ]
    if perfil_pode(usuario.perfil, Funcao.VENDA):  # gestor e operador: é a tela inicial
        paginas["Vendas"] = [st.Page("paginas/vendas.py", title="Vendas", default=True)]
    if perfil_pode(usuario.perfil, Funcao.CAIXA):
        paginas["Caixa"] = [st.Page("paginas/caixa.py", title="Caixa")]
    if perfil_pode(usuario.perfil, Funcao.COMPRAS):
        paginas["Compras"] = [st.Page("paginas/compras.py", title="Compras")]
    if perfil_pode(usuario.perfil, Funcao.FINANCEIRO):
        paginas["Financeiro"] = [st.Page("paginas/financeiro.py", title="Financeiro")]
    if perfil_pode(usuario.perfil, Funcao.ESTOQUE):
        paginas["Estoque"] = [
            st.Page("paginas/estoque_saldos.py", title="Saldos e histórico"),
            st.Page("paginas/estoque_inventario.py", title="Inventário"),
        ]
    if perfil_pode(usuario.perfil, Funcao.USUARIOS):
        paginas["Administração"] = [st.Page("paginas/usuarios.py", title="Usuários")]

navegacao = st.navigation(paginas)  # antes da lateral: o page_link do perfil só enxerga páginas já registradas
if usuario is not None and usuario.ativo:
    tema.lateral(usuario, pagina_perfil)
navegacao.run()
