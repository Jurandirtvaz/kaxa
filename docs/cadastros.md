# Kaxa — Cadastros

Categorias, produtos, fornecedores e clientes. Manutenção é função `CADASTROS` (só gestor). O operador não vê as páginas; no PDV ele usa `vendas.buscar_produtos` (produtos, com saldo) e `parceiros.buscar_clientes_para_venda` (clientes), da função `CONSULTA_PDV`.

## Regras

| Cadastro | Regra |
| --- | --- |
| Categoria | Nome único, sem diferenciar maiúsculas nem espaços nas pontas. |
| Produto | Código único, gerado pelo sistema em sequência crescente (1, 2, 3...) e nunca alterado; números de produtos removidos não voltam. O gestor não digita o código. Código de barras opcional e único quando informado; campo vazio vira nulo, e vários produtos podem ficar sem código de barras (o código interno é obrigatório e gerado pelo sistema). Preço de venda maior que zero, com 2 casas (aceita vírgula). Custo (preço de compra) opcional, zero ou mais, só visível ao gestor: é o custo atual, e a lista mostra a margem sobre o preço de venda. O histórico de custos fica nos itens de compra (módulo de compras), que também atualizam este valor no recebimento. Estoque mínimo inteiro, zero ou mais. Precisa de categoria ativa. |
| Fornecedor e cliente | Nome obrigatório. Documento opcional (CPF ou CNPJ, só dígitos, aceita pontuação na digitação) e único dentro da própria tabela. Telefone e e-mail opcionais; e-mail é validado. |

## Remover × inativar

- **Remover** apaga o registro, mas só se nada o referencia. A regra fica no banco: as chaves estrangeiras não têm cascata, então o PostgreSQL recusa apagar registro com vínculo e o serviço mostra "Inative-o em vez de remover". Isso vale automaticamente para os vínculos de estoque, compras e vendas.
- **Inativar** preserva o registro e o histórico. Produto inativo some da consulta do PDV (por nome, código ou código de barras), mas continua em relatórios e movimentos antigos. Reativar produto exige categoria ativa.
- Categoria inativa não recebe produtos novos.

## Preço

Alterar o preço vale para vendas futuras. Venda e compra gravam o preço ou custo do momento em seus próprios itens, então o histórico não muda.

## Consultas para os demais módulos

| Serviço | Uso | Retorna |
| --- | --- | --- |
| `produtos.listar(ator, busca, incluir_inativos)` | Compras, estoque, gestão | Todos os campos e nome da categoria |
| `produtos.buscar_para_venda(ator, termo)` | Consulta enxuta de produto, sem saldo (a tela do PDV usa `vendas.buscar_produtos`, que inclui o saldo) | Só ativos; `id`, `codigo`, `codigo_barras`, `nome`, `preco_venda`. O texto busca por trecho só no nome; código e código de barras só casam digitados por inteiro, e então vêm primeiro. |
| `parceiros.listar(ator, "fornecedor" \| "cliente", ...)` | Compras, vendas | Todos os campos |
| `parceiros.buscar_clientes_para_venda(ator, termo)` | Pedido e venda no balcão | Só ativos; `id`, `nome`, `documento` |
| `categorias.listar(ator, incluir_inativas)` | Telas de produto | Com a contagem de produtos |
