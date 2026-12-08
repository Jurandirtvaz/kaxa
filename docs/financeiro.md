# Kaxa — Financeiro

Contas a pagar e a receber, baixa manual, lançamento avulso, fluxo realizado e conferência da gaveta. Tudo é a função `FINANCEIRO` (só gestor); o operador é barrado na página e no serviço. Código em `kaxa/services/financeiro.py` e `paginas/financeiro.py` (menu *Financeiro*).

## Ideias principais

- **Título** é a conta: `pagar` (compra recebida, despesa avulsa) ou `receber` (venda, receita avulsa). Nasce `aberto` e vira `liquidado`, `cancelado` ou `estornado`.
- **Baixa** (`titulo_baixa`) é o evento financeiro, com a data em que o dinheiro se moveu. Cada título tem no máximo uma baixa e um estorno.
- **Pedido de compra aberto não é dívida.** Só o recebimento da mercadoria cria o título a pagar. O painel mostra os pedidos em aberto à parte.
- **Gaveta não é financeiro.** Fundo inicial, suprimento e sangria não são título e não entram em receita nem despesa.

## Telas

| Seção | O que mostra |
| --- | --- |
| Painel | **Total a pagar** e **Total a receber** em aberto, com o vencido em destaque; agrupados por fornecedor e por cliente (título sem parceiro fica em "Sem vínculo"); pedidos de compra ainda não recebidos, à parte. |
| Pendências e baixa | Lista filtrável por tipo, situação e vencidos (abertos primeiro, vencimento mais antigo no topo). O botão *Abrir* da linha abre o título com a trilha de baixa e estorno, a origem (compra, venda ou avulso) e o botão de baixa, com confirmação. |
| Fluxo realizado | Entradas, saídas e saldo por **data da baixa**, resumo por dia e cada evento com a origem. |
| Lançamento avulso | Despesa ou receita sem compra nem venda, com categoria, fornecedor ou cliente opcional, vencimento e opção "já pago/recebido hoje". |
| Categorias | Cria e inativa categorias financeiras. |
| Gaveta | Sessões de caixa com fundo, esperado, contado e diferença, separadas do fluxo. |

## Regras

- **Quitar** é integral e manual: paga a conta ou recebe o valor (por exemplo, a liquidação do cartão). Repetir a baixa é recusado, então não duplica a saída.
- **Cartão pendente** só entra no realizado quando for liquidado. Dinheiro e Pix já nascem liquidados na venda.
- **Sinal no fluxo:** baixa de `receber` é entrada, baixa de `pagar` é saída, e o estorno inverte o sinal. Uma venda em dinheiro cancelada aparece como entrada de R$ 16 e saída de R$ 16 (saldo zero), cada uma na sua data.
- **Dia** é o de Recife: uma baixa às 22h30 de 03/12 cai em 03/12, não em 04/12 (UTC).
- **Cancelar** só vale para lançamento avulso ainda aberto. Título de compra ou venda segue o documento de origem (compra não tem estorno; venda se cancela pelo PDV).
- **Categorias do sistema** (`Compra de mercadorias`, `Venda de mercadorias`) não podem ser inativadas nem usadas em lançamento avulso. Nome de categoria é único entre os dois tipos, ignorando maiúsculas.
- **Fornecedor** só em conta a pagar e **cliente** só em conta a receber (restrições do banco). Parceiro inativo não entra em lançamento novo.

## Serviços públicos

| Serviço | Retorna ou faz |
| --- | --- |
| `financeiro.painel(ator)` | Totais a pagar e a receber (com quantidade e vencido), grupos por fornecedor e cliente, pedidos abertos. |
| `financeiro.listar_titulos(ator, tipo, status, fornecedor_id, cliente_id, so_vencidos)` | Títulos com categoria, parceiro, origem e `vencido`. |
| `financeiro.obter_titulo(ator, titulo_id)` | O título com a trilha de baixas e estornos. |
| `financeiro.quitar(ator, titulo_id, observacao)` | Baixa integral na data de agora; trava o título (`FOR UPDATE`). |
| `financeiro.lancar_avulso(ator, tipo, categoria_id, descricao, valor, vencimento, fornecedor_id, cliente_id, ja_liquidado)` | Cria o título avulso; opcionalmente já com a baixa de hoje. |
| `financeiro.cancelar_avulso(ator, titulo_id)` | Cancela avulso aberto. |
| `financeiro.fluxo_realizado(ator, inicio, fim)` | Eventos do período com valor assinado, entradas, saídas, saldo e resumo por dia. Dias inclusivos no horário da loja. |
| `financeiro.listar_categorias`, `criar_categoria`, `definir_categoria_ativa` | Manutenção das categorias financeiras. |

## Limitações aceitas

- Baixa só integral, sem pagamento parcial e sem estorno de baixa de compra ou de lançamento avulso.
- A baixa grava o momento em que foi registrada; não há data de pagamento retroativa pela tela.
