# Kaxa — Vendas e PDV

Venda de balcão, cancelamento pelo gestor, histórico e comprovante. Vender é a função `VENDA` (gestor e operador); cancelar é `CANCELAR_VENDA` (só gestor). A busca de produto (`vendas.buscar_produtos`, com preço e saldo) usa `CONSULTA_PDV`.

## O que uma venda grava

Numa única transação, em `vendas.finalizar_na_transacao`:

| Registro | Detalhe |
| --- | --- |
| `venda` | Sessão de caixa, cliente (opcional), total, `chave_idempotencia`, quem vendeu e quando. |
| `venda_item` | Produto, quantidade, **preço histórico** e **custo histórico** (`custo_unitario`, copiado de `produto.custo`; fica nulo se o produto não tem custo). |
| `pagamento` | Um meio por venda: `dinheiro`, `pix` ou `cartao`. Em dinheiro guarda o valor recebido e o banco calcula o troco. |
| `estoque_movimento` | `saida_venda` por item, com origem `venda_id` e o saldo logo após o movimento. |
| `caixa_movimento` | `venda_dinheiro` com o total, só quando o meio é dinheiro. |
| `titulo` | A receber, categoria "Venda de mercadorias", descrição "Venda #id", vencimento hoje, `cliente_id` quando há cliente. |
| `titulo_baixa` | Dinheiro e Pix já nascem **liquidados** (baixa do valor total). Cartão fica **a receber** até a liquidação manual. |

Pix e cartão geram pagamento e título, mas não mexem na gaveta. O esperado da gaveta só soma o dinheiro.

Exemplo do critério de aceite: caixa aberto com R$ 40, venda de 2 unidades a R$ 8 em dinheiro com R$ 20 recebidos → troco R$ 4, estoque 10 → 8, gaveta esperada R$ 56, título de R$ 16 liquidado.

## Regras da finalização

- **Preço no servidor.** O carrinho leva só `(produto_id, quantidade)`. Na venda direta o preço vem do cadastro no momento da venda (preço vigente); mudar o preço depois não altera vendas antigas. Na conversão de pedido vale o preço cotado, não o do cadastro (ver *Orçamentos e pedidos*).
- **Itens.** Produto ativo, quantidade inteira maior que zero. O mesmo produto repetido soma as quantidades (um item por produto na venda).
- **Estoque.** A saída usa `UPDATE ... WHERE quantidade >= n`: sem saldo, a venda inteira é recusada ("Estoque insuficiente de X: disponível n, pedido m") e nada é gravado. O CHECK `quantidade >= 0` do saldo é a última barreira.
- **Dinheiro.** Exige valor recebido maior ou igual ao total. Pix e cartão ignoram valor recebido. A referência (NSU, id do Pix) é opcional.
- **Caixa.** Exige sessão aberta, travada com `FOR UPDATE` no começo: o fechamento não passa no meio da venda.
- **Tudo ou nada.** Qualquer falha desfaz venda, itens, pagamento, estoque, gaveta e título.
- **Reenvio.** A página gera um UUID por carrinho e só o troca depois do sucesso. Se a chave já tem venda, o serviço devolve a original (`repetida = True`) sem gravar nada. A conferência é refeita depois de travar a sessão, para cobrir dois envios simultâneos; o UNIQUE em `venda.chave_idempotencia` é a rede de segurança.
- **Cliente.** Opcional, deve estar ativo.

Ordem de travas (a do MER): sessão de caixa → pedido → título → saldos de estoque em ordem de `produto_id`.

## Cancelamento

`vendas.cancelar(ator, venda_id, motivo, reembolso_confirmado)`, só gestor:

1. Só durante o **turno de caixa em que a venda ocorreu**. Com o caixa daquele turno fechado, o cancelamento é recusado (e o banco repete a regra por trigger).
2. Motivo obrigatório. Venda já cancelada não cancela de novo (`venda_cancelamento.venda_id` é UNIQUE e a venda é travada).
3. **Título aberto** (cartão pendente): vira `cancelado`, sem reembolso.
4. **Título liquidado** (dinheiro, Pix ou cartão que já foi baixado): exige `reembolso_confirmado`, isto é, o gestor confirma que devolveu o valor ao cliente. Só então grava o `titulo_baixa` de **estorno** (valor copiado da baixa original, ligado ao cancelamento) e o título passa a `estornado`. O cancelamento guarda quem confirmou e quando.
5. Repõe o estoque (`entrada_cancelamento`, origem `venda_cancelamento_id`, motivo da venda).
6. Em dinheiro, lança `devolucao_dinheiro` na gaveta com o total.
7. A venda passa a `cancelada` (estado final). Venda, itens e pagamento originais ficam preservados.

## Tela

Página *Vendas*, em três abas:

1. **Vender.** Se o caixa está fechado, avisa. Senão: busca por nome, código ou código de barras (código inteiro com um único resultado entra direto no carrinho, como um leitor faria); carrinho com quantidade editável, subtotal e total; meio de pagamento; valor recebido e **troco** em dinheiro; cliente opcional; **Finalizar venda**. Depois da venda, mostra o comprovante e *Nova venda*. Se o servidor recusar, o erro aparece e o carrinho e a chave são mantidos: tentar de novo não duplica nada.
2. **Histórico.** Filtro por período e situação, totais das vendas concluídas, tabela e **comprovante**. Totais e tabela vêm dos registros retornados pela consulta, limitada a 200 vendas (`vendas.listar`, `limite=200`): em período com mais vendas, só as 200 mais recentes entram. O gestor (`HISTORICO_VENDAS`) vê as vendas de todos; o operador vê só as que ele fez, e o filtro vale no serviço, não só na tela. O comprovante abre pela lista *Ver comprovante* (escolha da venda), não por clique na linha da tabela. Só o gestor vê o formulário de cancelamento (com a confirmação do reembolso quando o título já está liquidado) enquanto o turno da venda está aberto.

3. **Orçamentos e pedidos.** O operador vê e mexe só nos documentos que ele criou; o gestor, em todos (o documento de outra pessoa responde "não encontrado" ao operador). Cria, lista, abre, cancela e converte em venda (gestor e operador, função `VENDA`), sobre `kaxa/services/pedidos.py`.
   - *Novo documento:* busca de produto, quantidades, tipo (orçamento ou pedido), cliente e observação opcionais. O preço cotado é o do cadastro no momento da criação e fica gravado em `pedido_item`. **Criar não baixa estoque, não mexe na gaveta e não gera título**: só existem `pedido` e `pedido_item`.
   - *Lista:* filtro por situação (padrão: abertos) e tipo; abrir um documento mostra itens, preços cotados e total.
   - *Cancelar:* só documento aberto; não há efeito a desfazer.
   - *Converter em venda:* só com o caixa aberto. Escolhe meio de pagamento (valor recebido e troco em dinheiro, referência em Pix e cartão) e chama `pedidos.converter`, que passa pela mesma finalização do PDV: **o preço cotado vale, mesmo que o cadastro tenha mudado**; o estoque é conferido na hora (sem saldo, a conversão é recusada e o documento continua aberto); a venda fica ligada ao documento (`venda.pedido_id`) e o documento passa a *Convertido em venda*, mostrando o número da venda. O comprovante aparece junto só para quem pode abri-lo: se o gestor converteu um pedido do operador, o operador vê o número da venda, mas o comprovante segue restrito ao gestor, porque o operador só abre as vendas que ele fez.
   - *Uma vez só:* o pedido é travado com `FOR UPDATE`, exige `aberto`, e `venda.pedido_id` é UNIQUE. Documento convertido ou cancelado não oferece converter nem cancelar. A página usa uma chave de idempotência por documento, descartada só após o sucesso: reenviar a mesma conversão devolve a mesma venda.
   - Depois de criar, converter ou cancelar, a página recarrega já na aba *Orçamentos e pedidos* (`st.tabs(default=...)`, Streamlit 1.68 ou mais novo).

O comprovante é operacional, sem valor fiscal. A tela *Caixa* traz o resumo das vendas do turno por meio de pagamento, com a indicação de quais passam pela gaveta. O operador vê esses totais agregados do turno, embora o histórico dele mostre só as próprias vendas.

## Regras no banco

| Tabela | Restrição |
| --- | --- |
| `venda` | `chave_idempotencia` UNIQUE; `pedido_id` UNIQUE; CHECK `total > 0`; trigger barra INSERT em sessão não aberta, DELETE, e qualquer UPDATE que não seja `concluida → cancelada`. |
| `venda_item` | UNIQUE (`venda_id`, `produto_id`); CHECK `quantidade > 0`, `preco_unitario > 0`, `custo_unitario >= 0`; `subtotal` gerado; trigger barra UPDATE e DELETE. |
| `pagamento` | `venda_id` UNIQUE (um meio por venda); CHECK de meio; dinheiro exige `valor_recebido >= valor` e os outros meios não têm valor recebido; `troco` gerado; trigger barra UPDATE e DELETE. |
| `venda_cancelamento` | `venda_id` UNIQUE; motivo não vazio; reembolso confirmado traz quem e quando juntos; trigger barra INSERT com a sessão da venda fechada, UPDATE e DELETE. |
| `estoque_movimento` | Ganha `venda_id` e `venda_cancelamento_id`; exatamente uma origem entre as quatro; cada tipo exige a sua (`saida_venda` → `venda_id`, `entrada_cancelamento` → `venda_cancelamento_id`...). |
| `caixa_movimento` | Ganha `venda_id` e `venda_cancelamento_id`; `venda_dinheiro` exige venda, `devolucao_dinheiro` exige cancelamento, os demais tipos não têm origem; UNIQUE parcial: uma entrada e uma devolução por documento. |
| `titulo` | Ganha `venda_id` UNIQUE (um título por venda); só em título `receber`; no máximo uma origem entre compra e venda. |
| `titulo_baixa` | Ganha `venda_cancelamento_id`, só em estorno e único. |
| `pedido`, `pedido_item` | Criados já nesta migração para congelar o schema: tipo `orcamento` ou `pedido`, estados `aberto`, `convertido`, `cancelado`; triggers barram exclusão de pedido fechado e mudança nos itens de pedido não aberto. |

## Consultas

| Serviço | Retorna |
| --- | --- |
| `vendas.buscar_produtos(ator, busca)` | Produtos ativos com preço e saldo. Código e código de barras só casam por inteiro e vêm primeiro. |
| `vendas.obter(ator, venda_id)` | Comprovante (o operador só abre venda feita por ele): venda, itens, pagamento (com troco), título e cancelamento. |
| `vendas.listar(ator, inicio, fim, sessao_id, status, limite=200)` | Gestor: todas as vendas. Operador: só as próprias. Histórico, mais recentes primeiro, no máximo 200; `inicio` e `fim` são dias inclusivos no horário da loja. |
| `vendas.resumo_por_meio(ator, sessao_id)` | Vendas concluídas do turno por meio de pagamento. |

## Notas de implementação

- `vendas.finalizar_na_transacao(conn, ator, sessao_id, itens, meio, chave, valor_recebido, referencia, cliente_id, pedido_id)` é a finalização única. Na conversão de pedido, `pedido_id` faz o serviço travar o pedido, exigir `aberto`, usar os itens e preços cotados dele, revalidar o estoque e marcá-lo `convertido`. A venda guarda o vínculo (`venda.pedido_id`, UNIQUE).
- A venda usa `financeiro.criar_titulo_na_transacao`, `quitar_na_transacao`, `cancelar_na_transacao` e `estornar_na_transacao`. Painel, baixa manual, lançamento avulso e fluxo realizado estão em [financeiro.md](financeiro.md).
- Limitações aceitas: quantidade inteira, um meio de pagamento por venda, um terminal, cancelamento só no turno da venda.
