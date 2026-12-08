# Kaxa

ERP simplificado com PDV para loja de conveniência. Python + Streamlit + PostgreSQL (Supabase), login Google, publicado no Streamlit Community Cloud.

Modelagem e regras: [docs/modelagem.md](docs/modelagem.md).

## Estrutura

```
app.py              ponto de entrada (navegação conforme o login)
kaxa/
  db.py             conexão e transações com o PostgreSQL
  auth.py           identidade Google, sessão e guards (exigir_login, exigir_acesso)
  permissoes.py     matriz de acesso por perfil e exigir() para serviços
  erros.py          AcessoNegado e RegraDeNegocio
  validacao.py      normalização de preço, preço, documento, e-mail e busca
  ui.py             componentes de interface compartilhados
  repositories/     SQL puro, um módulo por agregado
  services/         regras de negócio (compra, venda, caixa...)
paginas/            telas Streamlit (só interface, chamam services)
migrations/         arquivos SQL versionados: 001_*.sql, 002_*.sql...
scripts/migrate.py  aplica migrações pendentes
docs/               MER, dicionário de dados, decisões
tests/              testes de regras e critérios de aceite
```

Camadas: `paginas` → `services` → `repositories` → banco. A interface nunca escreve SQL e o `st.session_state` nunca é fonte oficial de dados.

## Executar localmente

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy .streamlit\secrets.toml.example .streamlit\secrets.toml   # depois preencha
python scripts/migrate.py
streamlit run app.py
```

## Migrações

Cada mudança de schema é um novo arquivo em `migrations/` com número sequencial. Arquivos já aplicados não são editados. `scripts/migrate.py` registra o que foi aplicado na tabela `schema_migrations`.

## Login com Google

Usa o login OIDC nativo do Streamlit (`st.login`). A identidade é o `sub` do Google; contas com e-mail não verificado são recusadas. Visitante só vê a página de entrada. Cada página de módulo chama `auth.exigir_acesso(Funcao.X)`, que verifica o login e a permissão do perfil.

**Configurar o Google Cloud**

1. [Google Cloud Console](https://console.cloud.google.com) > APIs e serviços > Tela de consentimento OAuth: tipo *Externo*; em modo *Teste*, adicione os e-mails de avaliação como usuários de teste.
2. Credenciais > Criar credenciais > ID do cliente OAuth > *Aplicativo da Web*.
3. URIs de redirecionamento autorizados:
   - local: `http://localhost:8501/oauth2callback`
   - hospedado: `https://SEU-APP.streamlit.app/oauth2callback`
4. Copie `client_id` e `client_secret` para a seção `[auth]` de `.streamlit/secrets.toml` (local) ou de *App settings > Secrets* (Streamlit Community Cloud). `redirect_uri` deve ser igual ao URI cadastrado; gere `cookie_secret` com `python -c "import secrets; print(secrets.token_hex(32))"`.

**Cancelamento e falha:** se a pessoa cancela na tela do Google (`access_denied`) ou a troca de token falha, o Streamlit volta para `/` sem criar sessão e registra o erro no log do servidor. O visitante cai na entrada, onde o botão *Entrar com Google* permite tentar de novo.

**Testes automatizados:** `python -m pytest`. O fluxo real com o Google é validado à mão: entre com uma conta Google cadastrada e ativa (conta sem cadastro ativo cai em *Acesso negado*). Logada, a pessoa cai em *Vendas* e abre *Meu perfil* pelo nome, no fim da lateral; *Sair* (em *Meu perfil*) volta à entrada; cancelar na tela do Google volta à entrada com o botão disponível.

## Usuários e permissões

Perfis `gestor` e `operador`, cadastro em `usuario` e matriz de acesso em [docs/permissoes.md](docs/permissoes.md), com o provisionamento do primeiro gestor e das contas de avaliação. Depois do login, conta sem cadastro ativo é negada; cada página e cada serviço validam o perfil no banco antes de agir.

**Testes com banco:** `python -m pytest` cria um schema temporário no banco do `secrets.toml`, aplica as migrações nele e o remove no fim, sem tocar nos dados reais. Sem banco acessível, esses testes são pulados.

## Cadastros

Categorias, produtos, fornecedores e clientes, mantidos só pelo gestor (menu *Cadastros*). Regras em [docs/cadastros.md](docs/cadastros.md). O PDV busca produtos por `vendas.buscar_produtos` (ativos, com preço e saldo) e clientes por `parceiros.buscar_clientes_para_venda` (ativos, só os campos do balcão). `produtos.buscar_para_venda` é a consulta enxuta de produto, sem saldo, que a tela não usa.

**Testes mais rápidos:** suba um PostgreSQL local com `docker compose up -d` e defina `KAXA_TEST_DATABASE_URL=postgresql://postgres:kaxa@localhost:5440/kaxa_teste` (PowerShell: `$env:KAXA_TEST_DATABASE_URL = "..."`). Sem a variável, os testes usam o banco do `secrets.toml` em schema temporário, bem mais lento.

## Estoque

Saldo por produto, histórico de movimentos e inventário por contagem, só para o gestor (menu *Estoque*). Regras, modelo e o serviço que compras e vendas usam para lançar entradas e saídas em [docs/estoque.md](docs/estoque.md). O fuso da loja (America/Recife) fica em `kaxa/relogio.py`.

## Caixa

Abertura com fundo inicial, suprimento, sangria, conferência do esperado e fechamento com valor contado e diferença, para gestor e operador (menu *Caixa*). A tela traz os totais do turno por meio de pagamento, inclusive para o operador, embora o histórico de vendas dele mostre só as próprias. O terminal aceita uma única sessão aberta e sessão fechada rejeita novos movimentos. O serviço também expõe o contrato que a venda usa para lançar o dinheiro da gaveta. Regras em [docs/caixa.md](docs/caixa.md).

## Compras

Pedido ao fornecedor aberto já com os itens e o custo de cada um, recebimento e cancelamento, só para o gestor (menu *Compras*). A lista de compras filtra por fornecedor e situação e abre o detalhe pelo botão *Abrir* da linha. Receber soma no estoque, atualiza o custo do produto e gera a conta a pagar na mesma transação. Regras em [docs/compras.md](docs/compras.md).

## Vendas

Balcão com busca por nome, código ou código de barras, carrinho, pagamento em dinheiro, Pix ou cartão, troco, comprovante e histórico, para gestor e operador (menu *Vendas*). A venda grava itens com preço e custo históricos, saída de estoque, entrada na gaveta (só dinheiro) e o título a receber na mesma transação, e reenviar a mesma venda não duplica nada. O histórico mostra ao gestor as vendas de todos; o operador vê só as que ele fez, e o comprovante é aberto escolhendo a venda na lista *Ver comprovante*. O gestor cancela a venda no turno em que ela ocorreu, com motivo, e o sistema repõe o estoque e reverte gaveta e financeiro (título já liquidado exige confirmar que o valor foi devolvido). A aba *Orçamentos e pedidos* cria, lista, cancela e converte documentos em venda pelo caixa aberto, com o preço cotado preservado (a venda direta usa o preço vigente do cadastro) e o vínculo guardado; criar um documento não mexe em estoque nem financeiro e a conversão acontece uma única vez. Regras em [docs/vendas.md](docs/vendas.md).

## Financeiro

Painel com **Total a pagar** e **Total a receber** (vencidos em destaque, por fornecedor e por cliente), pendências com baixa manual (botão *Abrir* na linha) e trilha até a compra ou venda de origem, fluxo realizado por data da baixa, lançamento de despesa e receita avulsa, categorias e a conferência da gaveta, separada do fluxo (menu *Financeiro*, só gestor). Pedido de compra ainda não recebido aparece à parte e não é dívida. Regras em [docs/financeiro.md](docs/financeiro.md).
