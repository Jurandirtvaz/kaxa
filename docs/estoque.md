# Kaxa — Estoque e inventário

Saldo por produto e local, histórico de movimentos e inventário por contagem. Tudo é função `ESTOQUE` (só gestor). O operador não vê as telas; a venda grava as saídas por meio do serviço interno (abaixo).

## Modelo

| Tabela | Papel |
| --- | --- |
| `local_estoque` | Onde o saldo é mantido. O escopo prevê um local; a migração já cadastra "Loja". |
| `estoque_saldo` | Saldo atual por (`produto_id`, `local_id`). CHECK `quantidade >= 0`. |
| `estoque_movimento` | Um registro por entrada ou saída: tipo, quantidade com sinal, `saldo_apos`, origem, motivo, responsável e momento. Nunca é alterado nem apagado. |
| `inventario`, `inventario_item` | A contagem: motivo, responsável, saldo do sistema, quantidade contada e `diferenca` (coluna gerada). |

Todo movimento tem **exatamente uma origem** (CHECK `num_nonnulls`). Hoje existem `inventario_id` (migração 006) e `compra_id` (007); a migração 009 (vendas) acrescenta `venda_id` e `venda_cancelamento_id` e refaz o CHECK. O sinal é coerente com o tipo: `entrada_compra` e `entrada_cancelamento` positivos, `saida_venda` negativo, `ajuste_inventario` de qualquer sinal (exige motivo).

## Regras

- **Sem estoque negativo.** A saída é um único `UPDATE estoque_saldo SET quantidade = quantidade - n WHERE ... AND quantidade >= n`. Zero linhas atualizadas significa saldo insuficiente. Duas saídas simultâneas se serializam pela trava da linha, e a segunda reavalia o saldo já reduzido. O CHECK do banco é a última barreira.
- **Movimento inválido não altera nada.** Tipo desconhecido, quantidade zero ou não inteira, sinal errado, origem ausente e ajuste sem motivo são recusados antes de tocar no saldo. Saída acima do saldo lança `RegraDeNegocio` ("Estoque insuficiente de X: disponível N, pedido M").
- **Inventário.** A contagem ajusta o saldo pela diferença (`contada − saldo do sistema`), com motivo obrigatório e responsável. Só produtos preenchidos na tela entram. Produto sem diferença fica registrado na contagem, mas não gera movimento. Os saldos são travados em ordem de `produto_id` antes de ler, e tudo é gravado numa transação.
- **Abaixo do mínimo.** Produto cujo saldo é menor que o `estoque_minimo` (igual ao mínimo não conta). A tela mostra a posição do momento do carregamento.
- **Hora.** Cada movimento grava o instante do `relogio.agora()` (America/Recife), não o `now()` do banco.

## Serviço para compras e vendas

Convenção do projeto: função pública abre a transação e autoriza; função `*_na_transacao` recebe a transação do chamador, não autoriza e nunca é chamada por página.

| Função | Uso |
| --- | --- |
| `estoque.registrar_movimento_na_transacao(conn, ator_id, produto_id, tipo, quantidade, origem_id, local_id=None, motivo=None, em=None)` | Um movimento. A coluna de origem sai do `tipo`: `entrada_compra` → `compra_id`, `saida_venda` → `venda_id`, `entrada_cancelamento` → `venda_cancelamento_id`, `ajuste_inventario` → `inventario_id`. |
| `estoque.registrar_movimentos_na_transacao(conn, ator_id, tipo, itens, origem_id, ...)` | Vários produtos de uma origem, em ordem crescente de `produto_id` (ordem de travas do MER), com o mesmo `em`. `itens` é `[(produto_id, quantidade com sinal)]`. |
| `estoque.local_padrao_id(conn)` | Id do local de estoque. |

Quem chama já autorizou a própria função (compra: `COMPRAS`; venda: `VENDA`) e deixa a exceção subir: a falha desfaz a compra ou a venda inteira.

## Consultas (gestor)

| Serviço | Retorna |
| --- | --- |
| `estoque.saldos(ator, busca, incluir_inativos, somente_abaixo_minimo)` | Um produto por linha, com `quantidade` (0 se nunca movimentou), `estoque_minimo`, `abaixo_minimo`. |
| `estoque.historico(ator, produto_id=None, limite=200)` | Movimentos do mais recente ao mais antigo, com `saldo_apos`, `responsavel` e `origem` (ex.: "Inventário #3"). |
| `estoque.contar(ator, motivo, {produto_id: contada})` | Aplica o inventário. Devolve inventário, itens e número de ajustes. |

## Fuso horário

`kaxa/relogio.py` fixa o fuso em `America/Recife` (o Streamlit Cloud roda em UTC). `relogio.congelado(momento)` fixa o relógio em testes e no script de carga com datas passadas; é estado global do processo e não vale dentro do app web.
