# Kaxa — Usuários e controle de acesso

O login só confirma **quem** é a pessoa. O acesso vem do cadastro na tabela `usuario`, consultado no banco a cada execução. Nada de perfil ou status fica em cache na sessão.

## Estados

| Status | Significado | Entra? |
| --- | --- | --- |
| `pendente` | Conta Google desconhecida que tentou entrar. Aguarda aprovação de um gestor. | Não |
| `ativo` | Autorizado, com perfil `gestor` ou `operador`. | Sim |
| `inativo` | Desativado por um gestor. | Não, a partir da próxima ação |

Transições (feitas por gestor): `pendente → ativo`, `ativo ↔ inativo`. O sistema nunca deixa de ter ao menos um gestor ativo.

## Matriz de acesso

Definida em [kaxa/permissoes.py](../kaxa/permissoes.py) (`MATRIZ`). Gestor tem todas as funções.

| Função | Gestor | Operador |
| --- | :-: | :-: |
| Usuários (provisionar, ativar, desativar, perfil) | ✔ | |
| Cadastros (produtos, categorias, fornecedores, clientes) | ✔ | |
| Consulta de produtos no PDV | ✔ | ✔ |
| Estoque (saldo, histórico, inventário) | ✔ | |
| Compras e recebimento | ✔ | |
| Caixa (abrir, suprimento, sangria, fechar) | ✔ | ✔ |
| Vendas e pedidos (o operador só vê e mexe nos próprios) | ✔ | ✔ |
| Histórico das próprias vendas | ✔ | ✔ |
| Histórico de todas as vendas | ✔ | |
| Cancelar venda | ✔ | |
| Financeiro | ✔ | |
| Dashboard (prevista para a 2ª VA; ainda sem tela no menu) | ✔ | |

O operador também vê, na tela *Caixa*, os totais agregados do turno por meio de pagamento (função `CAIXA`), embora o histórico individual de vendas mostre só as próprias.

## Como a autorização é aplicada

- **Página:** `auth.exigir_acesso(Funcao.X)` no topo. Visitante vê a entrada; conta sem cadastro ativo vê "Acesso negado"; perfil sem a função vê a negativa. Vale para acesso por URL direta. O `app.py` também só lista as páginas permitidas.
- **Serviço:** toda função de negócio chama `permissoes.exigir(conn, usuario_id, Funcao.X)` com a transação em andamento, **antes** de ler ou alterar dados protegidos. Devolve a linha do usuário; o `id` dela vai nas colunas `*_por` do evento. Sem usuário identificado, a operação é recusada.

```python
with db.transacao() as conn:
    usuario = permissoes.exigir(conn, ator_id, Funcao.COMPRAS)   # AcessoNegado se não puder
    ...                                                          # grava com criado_por = usuario["id"]
```

## Provisionamento

1. **Primeiro gestor:** coloque o e-mail em `[app] gestores_iniciais` do `secrets.toml` (ou dos Secrets da hospedagem). No primeiro login ele nasce `ativo`/`gestor`. Só vale na criação: se o cadastro já existir, o status não é alterado.
2. **Demais usuários:** o gestor abre *Usuários > Pré-cadastrar acesso* e informa e-mail, nome e perfil. O cadastro nasce `ativo`.
3. **Vínculo com a conta Google:** no primeiro login, o `sub` do Google é gravado no cadastro com o mesmo e-mail. Depois disso o `sub` identifica a conta. Se o e-mail já estiver vinculado a outro `sub`, o acesso é negado.
4. **Conta não cadastrada** que entra com o Google cria um cadastro `pendente`; o gestor ativa em *Usuários > Alterar usuário*.
5. **Desativar:** *Usuários > Alterar usuário > Desativar acesso*. A próxima ação protegida da pessoa é recusada.

## Contas de avaliação

1. Coloque o e-mail do avaliador gestor em `gestores_iniciais`, ou, se já houver um gestor, pré-cadastre-o com perfil `gestor`.
2. Pré-cadastre uma conta com perfil `operador`.
3. No app em modo *Teste* do Google Cloud, adicione os dois e-mails em *Público > Usuários de teste*; senão o Google bloqueia o login antes de chegar ao Kaxa.
