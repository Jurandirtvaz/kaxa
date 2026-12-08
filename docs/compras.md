# Kaxa — Compras e contas a pagar

Compra ao fornecedor, recebimento e a pendência financeira que ele gera. Tudo é função `COMPRAS` (só gestor). A quitação do título, o painel geral e o fluxo realizado ficam no módulo Financeiro ([financeiro.md](financeiro.md)).

## Dois estados que não se misturam

| Situação | Significa | Efeito |
| --- | --- | --- |
| **Pedido aberto** (`compra.status = 'aberta'`) | Pedido feito ao fornecedor, mercadoria ainda não chegou. | Nenhum: não mexe em estoque, não gera título, não é dívida. |
| **A pagar** (título `aberto`) | Mercadoria recebida e conta não quitada. | Estoque já aumentou; a conta existe e tem vencimento. |

Na lista de compras a situação (*Pedido aberto*, *Recebida*, *Cancelada*) e o pagamento (*A pagar*, *Pago*…) aparecem em colunas separadas. O serviço `compras.resumo_por_fornecedor` traz por fornecedor o **vencido** (a pagar com vencimento anterior a hoje, no fuso de Recife) e o total já comprado; nenhuma tela o usa hoje. O painel do Financeiro lê outra fonte: `financeiro.painel` consulta os títulos em aberto por fornecedor.

## Fluxo

1. **Abrir** (`compras.criar`): fornecedor ativo, vencimento (não anterior a hoje), observação e **ao menos um item**. Cabeçalho e itens são gravados numa única transação: um item inválido desfaz tudo e a compra sai com a situação *Pedido aberto*. Não mexe em estoque, não gera conta a pagar e não altera o custo do produto.
2. **Itens** (`compras.salvar_item`, `remover_item`): produto ativo, quantidade inteira maior que zero e custo unitário (zero é aceito, para brinde). Sem custo informado vale o custo atual do produto; se ele não tiver, o serviço exige. Um item por produto: repetir o produto substitui quantidade e custo, na abertura e depois. Só compra aberta muda, e ela nunca fica sem itens: remover o último é recusado (para desistir, cancele o pedido).
3. **Receber** (`compras.receber`), integral e numa única transação:
   1. trava a compra (`FOR UPDATE`); se já está `recebida`, devolve sem repetir nada;
   2. exige fornecedor ativo, ao menos um item e total maior que zero;
   3. cria o título `pagar` (categoria "Compra de mercadorias", descrição "Compra #id - fornecedor", valor = soma dos itens, vencimento da compra, `fornecedor_id` preenchido);
   4. lança `entrada_compra` para cada item, em ordem de `produto_id`, com origem `compra_id`;
   5. atualiza `produto.custo` com o custo unitário da compra (último custo recebido; o histórico fica em `compra_item.custo_unitario`);
   6. marca a compra `recebida`, fixa `total`, `recebido_por` e `recebido_em`.
4. **Cancelar** (`compras.cancelar`): só pedido aberto; estado final. Não há efeito a desfazer.

Qualquer falha desfaz tudo: sem título, sem movimento, sem custo alterado, compra continua aberta.

## Tela

Uma só página, *Compras*, de cima para baixo:

1. **Nova compra**: fornecedor, vencimento, observação e os itens (produto, quantidade, custo unitário). Os itens ficam numa lista provisória, com subtotal, total e remoção; nada é gravado até **Abrir compra**, que só habilita com ao menos um item. Depois de gravar, o formulário e a lista são limpos.
2. **Compras registradas** (no fim da página): filtros por fornecedor e situação, mais recentes primeiro. A lista mostra só o resumo; o botão **Abrir** da linha abre o detalhe da compra.
3. **Detalhe**: tela própria, com *Voltar para a lista* (não fica embutido na lista). Mostra cabeçalho e itens. Pedido aberto permite adicionar ou alterar item, remover item, receber e cancelar (ambos com caixa de confirmação). Recebida e cancelada são somente leitura.

## Regras no banco

| Tabela | Restrição |
| --- | --- |
| `compra` | CHECK `status`; CHECK `recebida` exige `recebido_em`, `recebido_por` e `total`; trigger barra DELETE de compra que não está aberta. |
| `compra_item` | UNIQUE (`compra_id`, `produto_id`); CHECK `quantidade > 0`, `custo_unitario >= 0`; trigger barra INSERT, UPDATE e DELETE quando a compra não está aberta. |
| `titulo` | `compra_id` UNIQUE (um título por compra: repetir o recebimento não duplica); CHECK `valor > 0`; `fornecedor_id` só em `pagar`, `cliente_id` só em `receber`; FK composta (`categoria_financeira_id`, `tipo`) impede categoria de receita em conta a pagar. |
| `titulo_baixa` | Criada aqui e usada pelo Financeiro para a quitação: no máximo uma baixa e um estorno por título. |
| `estoque_movimento` | Ganha `compra_id` na migração 007; o CHECK de origem passa a exigir exatamente uma entre `compra_id` e `inventario_id`. A migração 009 amplia para quatro origens (`compra_id`, `venda_id`, `venda_cancelamento_id`, `inventario_id`). |

`categoria_financeira` já vem com as categorias padrão (Compra de mercadorias, Aluguel, Energia, Agua, Internet e telefone, Salarios, Impostos e taxas, Outras despesas, Venda de mercadorias, Outras receitas), sem acento, como os demais cadastros.

## Consultas

| Serviço | Retorna |
| --- | --- |
| `compras.obter(ator, compra_id)` | Compra com fornecedor, itens, `valor` e, depois do recebimento, o título gerado (a pendência). |
| `compras.listar(ator, fornecedor_id, status)` | Mais recentes primeiro, com nº de itens, valor e situação do pagamento. |
| `compras.resumo_por_fornecedor(ator)` | Por fornecedor: pedidos em aberto (quantidade e valor), a pagar, vencido, compras recebidas e total comprado. |

## Notas de implementação

- `financeiro.criar_titulo_na_transacao(conn, ator, tipo, categoria, descricao, valor, vencimento, compra_id=, fornecedor_id=, cliente_id=, em=)` cria o título sem autorizar; o recebimento da compra o usa para o título a pagar e a venda, para o título a receber.
- Quitação, painel de total a pagar e a receber e despesas avulsas são funções do mesmo módulo Financeiro.
- Limitação aceita: não há estorno de recebimento. Erro de recebimento se corrige com inventário e um lançamento financeiro, não desfazendo a compra.
