# Kaxa — Modelagem do banco

## Convenções

- Chave primária: `id bigint GENERATED ALWAYS AS IDENTITY`.
- Dinheiro: `numeric(12,2)`. Quantidade: `integer` (venda por unidade).
- Momento de cada evento: `timestamptz`. Relatórios convertem para a data local da loja com `AT TIME ZONE 'America/Recife'`.
- Colunas `*_por` (e `aberta_por`, `fechada_por`, `cancelado_por`...) referenciam `usuario.id` e identificam o responsável pela operação. Nos diagramas essas ligações com `usuario` são omitidas para não poluir o desenho; as colunas aparecem como FK em cada tabela.
- Registro com histórico não é apagado: cadastros são inativados (`ativo = false`) e efeitos já confirmados são corrigidos por registros de reversão.
- Nos diagramas, `"opcional"` marca coluna que aceita NULL. As demais são NOT NULL.
- Chaves estrangeiras usam o padrão do PostgreSQL (`NO ACTION`): o banco recusa apagar registro referenciado e não há `ON DELETE CASCADE` em nenhuma tabela.

## 1. Acesso e cadastros

```mermaid
erDiagram
    usuario {
        bigint id PK
        text email UK
        text google_sub UK "opcional; preenchido no 1º login"
        text nome
        text perfil "gestor | operador"
        text status "pendente | ativo | inativo"
        timestamptz ultimo_acesso_em "opcional"
        timestamptz criado_em
        timestamptz atualizado_em
    }
    categoria {
        bigint id PK
        text nome UK
        boolean ativo
        timestamptz criado_em
        timestamptz atualizado_em
    }
    produto {
        bigint id PK
        bigint categoria_id FK
        text codigo UK
        text codigo_barras UK "opcional"
        text nome
        numeric preco_venda
        numeric custo "opcional; custo atual"
        integer estoque_minimo
        boolean ativo
        timestamptz criado_em
        timestamptz atualizado_em
    }
    fornecedor {
        bigint id PK
        text nome
        text documento UK "opcional; CNPJ ou CPF"
        text telefone "opcional"
        text email "opcional"
        boolean ativo
        timestamptz criado_em
        timestamptz atualizado_em
    }
    cliente {
        bigint id PK
        text nome
        text documento UK "opcional; CPF ou CNPJ"
        text telefone "opcional"
        text email "opcional"
        boolean ativo
        timestamptz criado_em
        timestamptz atualizado_em
    }
    categoria ||--o{ produto : agrupa
```

## 2. Estoque

```mermaid
erDiagram
    local_estoque {
        bigint id PK
        text nome UK
        boolean ativo
    }
    estoque_saldo {
        bigint produto_id PK, FK
        bigint local_id PK, FK
        integer quantidade "nunca negativa"
        timestamptz atualizado_em
    }
    estoque_movimento {
        bigint id PK
        bigint produto_id FK
        bigint local_id FK
        text tipo "entrada_compra | saida_venda | entrada_cancelamento | ajuste_inventario"
        integer quantidade "com sinal: + entra, - sai"
        integer saldo_apos "saldo logo após o movimento"
        bigint compra_id FK "opcional"
        bigint venda_id FK "opcional"
        bigint venda_cancelamento_id FK "opcional"
        bigint inventario_id FK "opcional"
        text motivo "opcional; obrigatório em ajuste"
        bigint criado_por FK
        timestamptz criado_em
    }
    inventario {
        bigint id PK
        bigint local_id FK
        text motivo
        bigint criado_por FK
        timestamptz criado_em
    }
    inventario_item {
        bigint id PK
        bigint inventario_id FK
        bigint produto_id FK
        integer saldo_sistema "saldo no momento da contagem"
        integer quantidade_contada
        integer diferenca "contada - sistema (coluna gerada)"
    }
    produto ||--o{ estoque_saldo : possui
    local_estoque ||--o{ estoque_saldo : guarda
    produto ||--o{ estoque_movimento : movimenta
    local_estoque ||--o{ estoque_movimento : ocorre_em
    local_estoque ||--o{ inventario : contado_em
    inventario ||--|{ inventario_item : contem
    produto ||--o{ inventario_item : contado
    inventario |o--o{ estoque_movimento : origina
```

## 3. Compras e financeiro

```mermaid
erDiagram
    compra {
        bigint id PK
        bigint fornecedor_id FK
        text status "aberta | recebida | cancelada"
        date vencimento
        numeric total "opcional; fixado no recebimento"
        text observacao "opcional"
        bigint criado_por FK
        timestamptz criado_em
        timestamptz atualizado_em
        bigint recebido_por FK "opcional"
        timestamptz recebido_em "opcional"
    }
    compra_item {
        bigint id PK
        bigint compra_id FK
        bigint produto_id FK
        integer quantidade
        numeric custo_unitario "custo histórico"
    }
    categoria_financeira {
        bigint id PK
        text nome UK "Compra de mercadorias, Venda de mercadorias, Aluguel, Energia..."
        text tipo "pagar | receber"
        boolean ativo
    }
    titulo {
        bigint id PK
        text tipo "pagar | receber"
        text status "aberto | liquidado | cancelado | estornado"
        bigint categoria_financeira_id FK "FK composta (id, tipo)"
        text descricao "ex.: Compra #12 - Distribuidora X"
        numeric valor
        date vencimento
        bigint compra_id FK, UK "opcional"
        bigint venda_id FK, UK "opcional"
        bigint fornecedor_id FK "opcional; só em pagar; preenchido pela compra"
        bigint cliente_id FK "opcional; só em receber; preenchido pela venda"
        bigint criado_por FK
        timestamptz criado_em
        timestamptz atualizado_em
    }
    titulo_baixa {
        bigint id PK
        bigint titulo_id FK
        text tipo "baixa | estorno"
        numeric valor "sempre positivo"
        timestamptz ocorrido_em "momento do evento; a baixa grava o instante do registro"
        bigint venda_cancelamento_id FK "opcional; origem do estorno"
        text observacao "opcional"
        bigint registrado_por FK
        timestamptz registrado_em
    }
    fornecedor ||--o{ compra : fornece
    fornecedor |o--o{ titulo : credor
    cliente |o--o{ titulo : devedor
    compra ||--|{ compra_item : contem
    produto ||--o{ compra_item : comprado
    compra |o--o| titulo : gera_conta_a_pagar
    categoria_financeira ||--o{ titulo : classifica
    titulo ||--o{ titulo_baixa : liquidado_por
    compra |o--o{ estoque_movimento : gera_entradas
```

## 4. Caixa, pedidos e vendas

```mermaid
erDiagram
    terminal {
        bigint id PK
        text nome UK
        bigint local_id FK
        boolean ativo
    }
    caixa_sessao {
        bigint id PK
        bigint terminal_id FK
        text status "aberta | fechada"
        numeric fundo_inicial
        bigint aberta_por FK
        timestamptz aberta_em
        bigint fechada_por FK "opcional"
        timestamptz fechada_em "opcional"
        numeric valor_esperado "opcional; calculado no fechamento"
        numeric valor_contado "opcional"
        numeric diferenca "opcional; contado - esperado"
    }
    caixa_movimento {
        bigint id PK
        bigint sessao_id FK
        text tipo "fundo_inicial | venda_dinheiro | suprimento | sangria | devolucao_dinheiro"
        numeric valor "com sinal: + entra na gaveta, - sai"
        bigint venda_id FK "opcional"
        bigint venda_cancelamento_id FK "opcional"
        text motivo "opcional; obrigatório em suprimento e sangria"
        bigint criado_por FK
        timestamptz criado_em
    }
    pedido {
        bigint id PK
        text tipo "orcamento | pedido"
        text status "aberto | convertido | cancelado"
        bigint cliente_id FK "opcional"
        text observacao "opcional"
        bigint criado_por FK
        timestamptz criado_em
        timestamptz atualizado_em
    }
    pedido_item {
        bigint id PK
        bigint pedido_id FK
        bigint produto_id FK
        integer quantidade
        numeric preco_unitario "preço cotado"
    }
    venda {
        bigint id PK
        bigint sessao_id FK
        bigint cliente_id FK "opcional"
        bigint pedido_id FK, UK "opcional; origem da conversão"
        text status "concluida | cancelada"
        numeric total
        uuid chave_idempotencia UK "protege contra duplo clique"
        bigint criado_por FK
        timestamptz concluida_em
    }
    venda_item {
        bigint id PK
        bigint venda_id FK
        bigint produto_id FK
        integer quantidade
        numeric preco_unitario "preço histórico"
        numeric custo_unitario "opcional; custo do produto no momento da venda"
        numeric subtotal "coluna gerada"
    }
    pagamento {
        bigint id PK
        bigint venda_id FK, UK
        text meio "dinheiro | pix | cartao"
        numeric valor
        numeric valor_recebido "opcional; só dinheiro"
        numeric troco "opcional; gerado: valor_recebido - valor; nulo em Pix e cartão"
        text referencia "opcional; NSU, id do Pix"
    }
    venda_cancelamento {
        bigint id PK
        bigint venda_id FK, UK
        text motivo
        bigint cancelado_por FK
        timestamptz cancelado_em
        bigint reembolso_confirmado_por FK "opcional"
        timestamptz reembolso_confirmado_em "opcional"
    }
    local_estoque ||--o{ terminal : abastece
    terminal ||--o{ caixa_sessao : abre
    caixa_sessao ||--o{ caixa_movimento : registra
    caixa_sessao ||--o{ venda : contem
    cliente |o--o{ pedido : solicita
    cliente |o--o{ venda : compra
    pedido ||--|{ pedido_item : contem
    produto ||--o{ pedido_item : cotado
    pedido |o--o| venda : convertido_em
    venda ||--|{ venda_item : contem
    produto ||--o{ venda_item : vendido
    venda ||--|| pagamento : paga_com
    venda ||--o| venda_cancelamento : cancelada_por
    venda |o--o| titulo : gera_conta_a_receber
    venda |o--o{ estoque_movimento : gera_saidas
    venda |o--o| caixa_movimento : entra_na_gaveta
    venda_cancelamento |o--o{ estoque_movimento : repoe
    venda_cancelamento |o--o| titulo_baixa : estorna
    venda_cancelamento |o--o| caixa_movimento : devolve
```

## 5. Restrições (dicionário de dados)

| Tabela | Restrição | Motivo |
| --- | --- | --- |
| usuario | `email` UNIQUE e CHECK `email = lower(btrim(email))`; `google_sub` UNIQUE; CHECK `perfil`, `status`, `nome` | Uma conta por e-mail Google; e-mail sempre normalizado; `sub` identifica a conta depois do primeiro login. |
| categoria | índice UNIQUE sobre `lower(btrim(nome))`; CHECK `btrim(nome) <> ''` | "Bebidas" e "bebidas" são a mesma categoria. |
| produto | `codigo` UNIQUE (gerado por sequência, imutável); `codigo_barras` UNIQUE (NULL permitido, vazio vira NULL); CHECK `preco_venda > 0`, `estoque_minimo >= 0`; FK `categoria_id` sem cascata | RF02. Produto com histórico não é apagado, só inativado. |
| fornecedor, cliente | `documento` UNIQUE (NULL permitido); CHECK `documento ~ '^([0-9]{11}|[0-9]{14})$'` | CPF ou CNPJ só com dígitos; a unicidade vale dentro de cada tabela. |
| estoque_saldo | PK (`produto_id`, `local_id`); CHECK `quantidade >= 0` | Impede estoque negativo mesmo com vendas concorrentes. |
| estoque_movimento | CHECK `quantidade <> 0`; CHECK `num_nonnulls(compra_id, venda_id, venda_cancelamento_id, inventario_id) = 1`; CHECK `tipo <> 'ajuste_inventario' OR motivo IS NOT NULL` | Todo movimento tem exatamente uma origem; ajuste exige motivo. |
| inventario_item | UNIQUE (`inventario_id`, `produto_id`); CHECK `quantidade_contada >= 0` | Um produto por contagem. |
| compra | CHECK `status`; CHECK `status <> 'recebida' OR (recebido_em IS NOT NULL AND total IS NOT NULL)` | Recebida sempre tem data e total. |
| compra_item | UNIQUE (`compra_id`, `produto_id`); CHECK `quantidade > 0`, `custo_unitario >= 0` | Item único por compra. |
| categoria_financeira | índice UNIQUE sobre `lower(btrim(nome))`; UNIQUE (`id`, `tipo`); CHECK `tipo`; CHECK `btrim(nome) <> ''` | Lista controlada: "Energia", "energia" e " Energia " são o mesmo nome e o banco aceita só um. Um UNIQUE simples em `nome` não bastaria, porque compara texto exato. O UNIQUE (`id`, `tipo`) permite a FK composta abaixo. |
| titulo | `compra_id` UNIQUE; `venda_id` UNIQUE; CHECK `num_nonnulls(compra_id, venda_id) <= 1`; CHECK `compra_id IS NULL OR tipo = 'pagar'`; CHECK `venda_id IS NULL OR tipo = 'receber'`; CHECK `valor > 0`; CHECK `fornecedor_id IS NULL OR tipo = 'pagar'` e `cliente_id IS NULL OR tipo = 'receber'`; `descricao` e `categoria_financeira_id` NOT NULL; FK (`categoria_financeira_id`, `tipo`) → `categoria_financeira` (`id`, `tipo`) | Um título por origem: repetir o recebimento não duplica a conta. Título sem origem é lançamento manual do gestor. A FK composta impede classificar uma conta a pagar com categoria de receita. Títulos de compra e venda recebem descrição e categoria automáticas. |
| titulo_baixa | CHECK `valor > 0`; UNIQUE parcial (`titulo_id`) WHERE `tipo = 'baixa'`; UNIQUE parcial (`titulo_id`) WHERE `tipo = 'estorno'` | No MVP a quitação é integral: no máximo uma baixa e um estorno. O valor não é digitado: a baixa copia `titulo.valor` e o estorno copia o valor da baixa original, na mesma transação e com o título travado (ver §8). |
| caixa_sessao | UNIQUE parcial (`terminal_id`) WHERE `status = 'aberta'`; CHECK `fundo_inicial >= 0`; CHECK de fechamento (aberta sem dados de fechamento; fechada com todos e `diferenca = valor_contado - valor_esperado`); trigger barra DELETE e UPDATE de sessão fechada | Um caixa aberto por terminal. Sessão fechada é definitiva. |
| caixa_movimento | CHECK `valor <> 0`; CHECK sinal coerente com `tipo` (sangria e devolução negativos); CHECK `motivo` preenchido em suprimento e sangria; trigger barra INSERT em sessão não aberta e UPDATE/DELETE | Saldo esperado = `COALESCE(SUM(valor), 0)` da sessão. Abertura com fundo zero não cria movimento. Sessão fechada rejeita movimentos. Detalhes em [caixa.md](caixa.md). |
| venda | `chave_idempotencia` UNIQUE; `pedido_id` UNIQUE; CHECK `total > 0` | Duplo clique e reenvio retornam a mesma venda; pedido vira no máximo uma venda. |
| venda_item | UNIQUE (`venda_id`, `produto_id`); CHECK `quantidade > 0`; `subtotal` GENERATED AS (`quantidade * preco_unitario`) | Preço histórico congelado. |
| pagamento | `venda_id` UNIQUE; CHECK `meio`; CHECK `meio <> 'dinheiro' OR (valor_recebido IS NOT NULL AND valor_recebido >= valor)`; CHECK `meio = 'dinheiro' OR valor_recebido IS NULL`; `troco` GENERATED AS (`valor_recebido - valor`) | Um meio por venda. Em CHECK, uma comparação com NULL resulta em NULL e o PostgreSQL aceita a linha; por isso o `IS NOT NULL` explícito. Troco calculado pelo banco. |
| venda_cancelamento | `venda_id` UNIQUE | Impede novo cancelamento. |

**Exclusões.** Todas as chaves estrangeiras usam o padrão `NO ACTION`, inclusive as dos itens: o banco recusa apagar registro referenciado, e não há CASCADE.

O app não oferece excluir compra nem pedido; a ação para desistir de um documento aberto é **Cancelar** (o documento fica com o status `cancelada`/`cancelado`). No banco, porém, a exclusão de um documento ainda aberto é possível e, se algum código a fizer, deve seguir esta ordem, numa única transação:
1. `SELECT ... FROM compra WHERE id = %s FOR UPDATE` e exige `status = 'aberta'` (em pedido, `'aberto'`).
2. `DELETE FROM compra_item WHERE compra_id = %s`.
3. `DELETE FROM compra WHERE id = %s`.

Triggers `BEFORE` funcionam como rede de segurança, caso algum código pule o serviço:
- Em `compra` e `pedido`, rejeitam DELETE quando o documento não está aberto.
- Em `compra_item` e `pedido_item`, rejeitam INSERT, UPDATE e DELETE quando o documento pai não está aberto.

Como os itens são excluídos antes do documento, o documento pai ainda existe e está aberto quando o trigger dos itens roda. Por isso não há caso especial.

Venda, movimentos, títulos, baixas e sessões nunca são excluídos: não há DELETE na aplicação para eles e as FKs barram exclusões indiretas.

## 6. Estados e transições

| Entidade | Transições | Quem dispara |
| --- | --- | --- |
| usuario | `pendente → ativo`, `ativo ↔ inativo` | Gestor. E-mails em `gestores_iniciais` nascem `ativo`/`gestor`. |
| compra | `aberta → recebida` (final), `aberta → cancelada` (final) | Gestor. Só compra `aberta` pode ser editada. |
| pedido | `aberto → convertido` (pela venda), `aberto → cancelado` | Operador/gestor. |
| caixa_sessao | `aberta → fechada` (final) | Gestor ou operador (função `CAIXA`). Sessão fechada rejeita vendas e movimentos. |
| venda | `concluida → cancelada` (final) | Gestor, somente enquanto a sessão da venda está aberta. |
| titulo | `aberto → liquidado` (baixa), `aberto → cancelado` (venda cancelada antes da liquidação), `liquidado → estornado` (estorno) | Gestor ou finalização da venda. |

## 7. Rastreabilidade das origens

| Evento | Registro | Origem |
| --- | --- | --- |
| Recebimento de compra | `estoque_movimento` (`entrada_compra`), `titulo` (`pagar`, categoria "Compra de mercadorias") | `compra_id` |
| Venda | `estoque_movimento` (`saida_venda`), `pagamento`, `titulo` (`receber`, categoria "Venda de mercadorias"), `caixa_movimento` (`venda_dinheiro`) | `venda_id` |
| Cancelamento | `estoque_movimento` (`entrada_cancelamento`), `titulo_baixa` (`estorno`), `caixa_movimento` (`devolucao_dinheiro`) | `venda_cancelamento_id` |
| Inventário | `estoque_movimento` (`ajuste_inventario`) | `inventario_id` |
| Despesa ou receita avulsa | `titulo` sem `compra_id`/`venda_id`, com `categoria_financeira_id` | `criado_por` (gestor) |
| Quitação | `titulo_baixa` (`baixa`) | `titulo_id` → compra, venda ou lançamento manual |
| Fundo, suprimento, sangria | `caixa_movimento` | `sessao_id` + `criado_por` |

Distinção pedida no guia: **pagamento** é o meio comercial da venda; **titulo_baixa** é o evento financeiro com data de liquidação; **caixa_movimento** é o dinheiro físico na gaveta. Pix e cartão geram pagamento e título, mas não geram movimento de gaveta.

## 8. Limites transacionais

Cada operação abaixo roda em uma única transação (`with transacao() as conn:`). Qualquer falha desfaz tudo.

**Ordem fixa de travas.** Toda operação que trava mais de um registro segue a mesma ordem:

`caixa_sessao` → documento (`compra`, `pedido` ou `venda`) → `titulo` → `estoque_saldo` (sempre em ordem crescente de `produto_id`)

Duas transações que seguem a mesma ordem esperam uma pela outra em vez de entrar em deadlock. Os saldos de estoque são travados pelas próprias escritas (`UPDATE` condicional na saída, `INSERT ... ON CONFLICT DO UPDATE` na entrada), feitas em ordem crescente de `produto_id`; só o inventário faz um `SELECT ... FOR UPDATE` prévio nos saldos. Registros criados na própria transação (um `INSERT` novo) não entram na ordem, porque ninguém mais os enxerga até o commit.

**Abrir caixa**
1. `INSERT` em `caixa_sessao`. O UNIQUE parcial barra um segundo caixa aberto no terminal.
2. Se `fundo_inicial > 0`, `INSERT` em `caixa_movimento` (`fundo_inicial`). Com fundo zero, nenhum movimento é criado.

**Suprimento e sangria**
1. `SELECT ... FROM caixa_sessao WHERE id = %s FOR UPDATE` e exige `status = 'aberta'`. Sem a trava, o caixa poderia ser fechado entre a verificação e o `INSERT`, e o movimento ficaria fora do valor esperado.
2. `INSERT` em `caixa_movimento` (`suprimento` com `+valor`, `sangria` com `-valor`) e motivo obrigatório. Na sangria, o valor não pode passar do esperado lido sob a trava.

**Receber compra**
1. `SELECT ... FROM compra WHERE id = %s FOR UPDATE`. Se `status = 'recebida'`, retorna sem fazer nada (repetição segura).
2. Valida fornecedor ativo, ao menos um item, quantidades positivas.
3. `INSERT` em `titulo` (`pagar`, categoria "Compra de mercadorias", descrição "Compra #id - fornecedor", valor = soma dos itens). O UNIQUE em `compra_id` barra duplicata.
4. Para cada item, em ordem crescente de `produto_id`: `INSERT ... ON CONFLICT DO UPDATE` em `estoque_saldo` (a escrita trava a linha) e `INSERT` em `estoque_movimento` (`entrada_compra`). Depois atualiza `produto.custo`.
5. `UPDATE compra SET status = 'recebida', total, recebido_por, recebido_em`.

**Finalizar venda (PDV e conversão de pedido)**
1. Se a `chave_idempotencia` já existe, retorna a venda existente.
2. `SELECT ... FROM caixa_sessao ... FOR UPDATE` e exige `status = 'aberta'`.
3. Se veio de pedido: `SELECT ... FROM pedido ... FOR UPDATE` e exige `aberto`.
4. Define os preços no servidor e exige produtos ativos: na venda direta, o preço vem de `produto.preco_venda` (preço vigente); na conversão de pedido, vale o `pedido_item.preco_unitario` cotado, mesmo que o cadastro tenha mudado.
5. Insere `venda`, `venda_item` e `pagamento`.
6. Para cada item, em ordem crescente de `produto_id`: `UPDATE estoque_saldo SET quantidade = quantidade - n WHERE ... AND quantidade >= n` (a escrita trava a linha e protege o saldo; zero linhas atualizadas recusa a venda inteira) e `INSERT` em `estoque_movimento` (`saida_venda`).
7. Dinheiro: `caixa_movimento` `venda_dinheiro` com `+total`.
8. `titulo` `receber` (categoria "Venda de mercadorias", descrição "Venda #id", valor = total da venda): dinheiro e Pix nascem `liquidado` com `titulo_baixa` de valor igual ao do título; cartão nasce `aberto`.
9. Se veio de pedido: `UPDATE pedido SET status = 'convertido'`.

**Cancelar venda**
1. `SELECT ... FROM caixa_sessao WHERE id = (sessão da venda) FOR UPDATE` e exige `status = 'aberta'`. Isso impede o fechamento no meio do cancelamento.
2. `SELECT ... FROM venda ... FOR UPDATE` e exige `concluida`.
3. `SELECT ... FROM titulo WHERE venda_id = %s FOR UPDATE`.
4. `INSERT` em `venda_cancelamento`. O UNIQUE em `venda_id` barra repetição.
5. Financeiro: título `aberto` → `cancelado`. Título `liquidado` (inclusive cartão já baixado) exige reembolso confirmado → `INSERT` em `titulo_baixa` (`estorno`, valor = valor da baixa original) e status `estornado`.
6. Repõe estoque com movimentos `entrada_cancelamento`, em ordem crescente de `produto_id`; o `INSERT ... ON CONFLICT DO UPDATE` em `estoque_saldo` trava cada linha.
7. Dinheiro: `caixa_movimento` `devolucao_dinheiro` com `-total`.
8. `UPDATE venda SET status = 'cancelada'`.

**Quitar título**
1. `SELECT ... FROM titulo WHERE id = %s FOR UPDATE` e exige `status = 'aberto'`. Disputa com o cancelamento pelo mesmo título: quem trava primeiro vence e o outro encontra o status já alterado.
2. `INSERT` em `titulo_baixa` (`baixa`, valor = `titulo.valor` lido no passo 1, `ocorrido_em` = momento do registro, `relogio.agora()`). O usuário não digita valor nem data: a quitação é sempre integral e na data do registro.
3. `UPDATE titulo SET status = 'liquidado'`.

**Ajustar inventário**: trava os saldos com `FOR UPDATE` em ordem de `produto_id`, grava `inventario`/`inventario_item` e cria `ajuste_inventario` só onde `diferenca <> 0`.

**Fechar caixa**: trava a sessão com `FOR UPDATE` e exige `aberta`; `valor_esperado = COALESCE(SUM(caixa_movimento.valor), 0)`; grava contado, diferença, usuário e data.

## 9. Fluxo financeiro realizado

O fluxo realizado usa a data do evento financeiro (`titulo_baixa.ocorrido_em`), não o vencimento nem a data de criação do título. Uma conta de energia lançada em novembro e paga em dezembro entra no realizado de dezembro.

Sinal de cada evento: entra `+` quando é baixa de título a receber; sai `-` quando é baixa de título a pagar; o estorno inverte o sinal da baixa correspondente.

```sql
SELECT (b.ocorrido_em AT TIME ZONE 'America/Recife')::date AS dia,
       c.nome                                             AS categoria,
       SUM(
           CASE WHEN t.tipo = 'receber' THEN 1 ELSE -1 END
         * CASE WHEN b.tipo = 'baixa'   THEN 1 ELSE -1 END
         * b.valor
       )                                                  AS valor
FROM titulo_baixa b
JOIN titulo t               ON t.id = b.titulo_id
JOIN categoria_financeira c ON c.id = t.categoria_financeira_id
WHERE b.ocorrido_em >= %(inicio)s
  AND b.ocorrido_em <  %(fim)s
GROUP BY 1, 2
ORDER BY 1, 2;
```

Conferência com os critérios de aceite: venda em dinheiro `+16`, estorno do cancelamento `-16`, quitação da compra `-50`. Realizado no período: `-50`.

## 10. Mapa de migrações

| Arquivo | Conteúdo | Guia |
| --- | --- | --- |
| `001_base.sql` | Função `set_atualizado_em()` | 02 |
| `002_usuarios.sql` | `usuario` | 03, 04 |
| `003_cadastros.sql` | `categoria`, `produto`, `fornecedor`, `cliente` | 05 |
| `004_codigo_automatico.sql` | Nomes sem acento; código do produto gerado por sequência | 05 |
| `005_custo_produto.sql` | `produto.custo` | 05 |
| `006_estoque.sql` | `local_estoque` (com local padrão), `estoque_saldo`, `inventario`, `inventario_item`, `estoque_movimento` | 06 |
| `007_compras.sql` | `compra`, `compra_item`, `categoria_financeira` (com categorias padrão), `titulo` (com `fornecedor_id` e `cliente_id` opcionais), `titulo_baixa`; trigger de documento fechado em compra; adiciona `compra_id` em `estoque_movimento` | 07 |
| `008_caixa.sql` | `terminal` (com terminal padrão), `caixa_sessao`, `caixa_movimento` (sem `venda_id` e `venda_cancelamento_id`, que a 009 acrescenta); triggers de sessão fechada e de movimento imutável | 08 |
| `009_vendas.sql` | `pedido`, `pedido_item`, `venda`, `venda_item` (com `custo_unitario`), `pagamento`, `venda_cancelamento`; trigger de documento fechado em pedido; adiciona `venda_id`/`venda_cancelamento_id` nas tabelas de movimento (estoque e caixa) e título, com o CHECK que liga cada coluna ao tipo do movimento de caixa | 09 |
| `010_relatorios.sql` | Planejada para a 2ª VA (views do dashboard). **Ainda não existe no repositório**; as migrações atuais vão até a `009`. | 2ª VA |

As colunas de origem entram junto com a tabela de origem. Por isso a migração que cria a origem também refaz o CHECK `num_nonnulls` de `estoque_movimento`.
