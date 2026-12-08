# Kaxa — Caixa

Terminal único, sessões (turnos) e movimentos físicos da gaveta. Tudo é função `CAIXA`, aberta a gestor e operador (menu *Caixa*). Pix e cartão não passam pela gaveta: o resumo das vendas do turno por meio de pagamento aparece na tela, para gestor e operador, e vem de [vendas.md](vendas.md). O operador vê os totais agregados do turno; o histórico individual de vendas dele mostra só as próprias.

## Modelo

| Tabela | Papel |
| --- | --- |
| `terminal` | Onde o caixa funciona. O escopo prevê um terminal; a migração já cadastra "Caixa 1", ligado ao local de estoque "Loja". |
| `caixa_sessao` | Um turno: fundo inicial, quem abriu e quando, e, depois do fechamento, quem fechou, quando, o esperado, o contado e a diferença. |
| `caixa_movimento` | Dinheiro físico que entra ou sai da gaveta, com sinal, tipo, motivo, responsável e momento. Nunca é alterado nem apagado. |

Tipos de movimento e sinal:

| Tipo | Sinal | Origem | Motivo |
| --- | --- | --- | --- |
| `fundo_inicial` | + | — | — |
| `suprimento` | + | — | obrigatório |
| `sangria` | − | — | obrigatório |
| `venda_dinheiro` | + | `venda_id` | — |
| `devolucao_dinheiro` | − | `venda_cancelamento_id` | — |

**Saldo esperado** = soma dos movimentos da sessão (`COALESCE(SUM(valor), 0)`). Não é guardado enquanto a sessão está aberta: é calculado a cada consulta. No fechamento o valor é gravado em `valor_esperado`.

## Regras

- **Uma sessão aberta por terminal.** O serviço confere antes e o índice único parcial `caixa_sessao_aberta_uk` (`terminal_id` onde `status = 'aberta'`) barra a corrida de duas aberturas simultâneas.
- **Abertura.** Fundo inicial maior ou igual a zero. Com fundo maior que zero nasce o movimento `fundo_inicial`; com fundo zero nenhum movimento é criado.
- **Suprimento e sangria.** Valor positivo e motivo obrigatório. O sinal vem do tipo (a sangria é gravada negativa). A sangria não pode passar do esperado na gaveta: ninguém tira da gaveta mais dinheiro do que ela deveria ter.
- **Fechamento.** Trava a sessão, calcula o esperado, grava o valor contado (zero é aceito), a `diferenca = contado − esperado`, o usuário e o momento. Diferença negativa é falta; positiva, sobra. Não há como reabrir.
- **Sessão fechada rejeita tudo.** Novo movimento e novo fechamento lançam `RegraDeNegocio`. O banco repete a regra por trigger, caso algum código pule o serviço.
- **Trava antes de gravar.** Todo movimento e o fechamento fazem `SELECT ... FOR UPDATE` na sessão. Sem a trava, o caixa poderia ser fechado entre a verificação e o INSERT, e o movimento ficaria fora do valor esperado. Com ela, quem chega depois espera e lê o status já atualizado.
- **Hora.** Cada evento grava o instante do `relogio.agora()` (America/Recife), não o `now()` do banco.

Exemplo do critério de aceite: fundo R$ 40, suprimento R$ 10, sangria R$ 5 → esperado R$ 45. Fechar contando R$ 44 grava diferença −R$ 1.

## Tela

Uma só página, *Caixa*:

1. **Caixa fechado:** formulário *Abrir caixa* com o fundo inicial.
2. **Caixa aberto:** quem abriu e quando; fundo, suprimentos, sangrias e **esperado na gaveta**; formulários de *Suprimento* e *Sangria* (valor e motivo); tabela de movimentos; *Fechar o caixa*. Para fechar é preciso informar o valor contado (a tela mostra a diferença prevista) e marcar a confirmação. Depois de fechar, a tela mostra esperado, contado e a diferença, e volta a oferecer a abertura.
3. **Turnos anteriores:** histórico de sessões com situação, quem abriu e fechou, esperado, contado e diferença.

## Contrato para a venda

Convenção do projeto: função pública abre a transação e autoriza; função `*_na_transacao` recebe a transação do chamador, não autoriza e nunca é chamada por página.

| Função | Uso |
| --- | --- |
| `caixa.travar_sessao_aberta_na_transacao(conn, sessao_id)` | Primeiro passo da venda e do cancelamento: trava a sessão e exige `aberta`. Mantém a ordem de travas do MER (sessão antes de documento, título e saldo). |
| `caixa.registrar_movimento_na_transacao(conn, ator_id, sessao_id, tipo, valor, origem_id=None, motivo=None, em=None)` | Lança um movimento na sessão aberta. `valor` é sempre positivo; o sinal vem do `tipo`. `venda_dinheiro` exige `origem_id` = id da venda; `devolucao_dinheiro`, o id do cancelamento. |
| `caixa.terminal_padrao_id(conn)` | Id do terminal. |

Quem chama já autorizou a própria função (venda: `VENDA`; cancelamento: `CANCELAR_VENDA`) e deixa a exceção subir: a falha desfaz a venda inteira, inclusive o movimento da gaveta. Sessão fechada lança `RegraDeNegocio` sem gravar nada.

`venda_id` e `venda_cancelamento_id` foram acrescentadas a `caixa_movimento` pela migração 009, com a FK, o CHECK que liga cada coluna ao seu tipo e o UNIQUE parcial (uma entrada e uma devolução por documento). A venda e o cancelamento usam este contrato; detalhes em [vendas.md](vendas.md).

## Consultas

| Serviço | Retorna |
| --- | --- |
| `caixa.sessao_atual(ator)` | A sessão aberta com `esperado_atual`, ou `None` se o caixa está fechado. |
| `caixa.resumo(ator, sessao_id)` | A sessão com `movimentos`, `totais` por tipo e `esperado`. |
| `caixa.listar_sessoes(ator, limite=50)` | Sessões da mais recente para a mais antiga. |

## Regras no banco

| Tabela | Restrição |
| --- | --- |
| `terminal` | Nome único sem diferenciar maiúsculas; CHECK `btrim(nome) <> ''`. |
| `caixa_sessao` | UNIQUE parcial (`terminal_id`) onde `aberta`; CHECK `fundo_inicial >= 0`; CHECK de fechamento: aberta não tem dados de fechamento, fechada tem todos e `diferenca = valor_contado − valor_esperado`; trigger barra DELETE e qualquer UPDATE de sessão já fechada. |
| `caixa_movimento` | CHECK `valor <> 0`; CHECK sinal coerente com o `tipo`; CHECK motivo preenchido em suprimento e sangria; trigger barra INSERT em sessão que não está aberta; trigger barra UPDATE e DELETE. |
