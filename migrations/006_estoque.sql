-- Estoque e inventário (etapa 06).
-- estoque_movimento nasce só com a origem `inventario_id`. As migrações de compras (007) e
-- vendas (009) adicionam `compra_id`, `venda_id` e `venda_cancelamento_id` e refazem o CHECK de origem.

CREATE TABLE local_estoque (
    id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome  text    NOT NULL,
    ativo boolean NOT NULL DEFAULT true,
    CONSTRAINT local_estoque_nome_ck CHECK (btrim(nome) <> '')
);
CREATE UNIQUE INDEX local_estoque_nome_uk ON local_estoque (lower(btrim(nome)));
-- O escopo prevê um único local. Ele já nasce cadastrado.
INSERT INTO local_estoque (nome) VALUES ('Loja');

CREATE TABLE estoque_saldo (
    produto_id    bigint      NOT NULL REFERENCES produto (id),
    local_id      bigint      NOT NULL REFERENCES local_estoque (id),
    quantidade    integer     NOT NULL DEFAULT 0,
    -- sem trigger: o serviço grava o momento do evento (relógio da loja)
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (produto_id, local_id),
    -- Última barreira contra estoque negativo, mesmo com vendas concorrentes.
    CONSTRAINT estoque_saldo_quantidade_ck CHECK (quantidade >= 0)
);
CREATE INDEX estoque_saldo_local_idx ON estoque_saldo (local_id);

CREATE TABLE inventario (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    local_id   bigint      NOT NULL REFERENCES local_estoque (id),
    motivo     text        NOT NULL,
    criado_por bigint      NOT NULL REFERENCES usuario (id),
    criado_em  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT inventario_motivo_ck CHECK (btrim(motivo) <> '')
);

CREATE TABLE inventario_item (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    inventario_id      bigint  NOT NULL REFERENCES inventario (id),
    produto_id         bigint  NOT NULL REFERENCES produto (id),
    saldo_sistema      integer NOT NULL,
    quantidade_contada integer NOT NULL,
    diferenca          integer GENERATED ALWAYS AS (quantidade_contada - saldo_sistema) STORED,
    CONSTRAINT inventario_item_uk        UNIQUE (inventario_id, produto_id),
    CONSTRAINT inventario_item_saldo_ck  CHECK (saldo_sistema >= 0),
    CONSTRAINT inventario_item_contada_ck CHECK (quantidade_contada >= 0)
);
CREATE INDEX inventario_item_produto_idx ON inventario_item (produto_id);

CREATE TABLE estoque_movimento (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    produto_id    bigint      NOT NULL REFERENCES produto (id),
    local_id      bigint      NOT NULL REFERENCES local_estoque (id),
    tipo          text        NOT NULL,
    quantidade    integer     NOT NULL,   -- com sinal: + entra, - sai
    saldo_apos    integer     NOT NULL,   -- saldo logo depois deste movimento
    inventario_id bigint      REFERENCES inventario (id),
    motivo        text,
    criado_por    bigint      NOT NULL REFERENCES usuario (id),
    criado_em     timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT estoque_movimento_tipo_ck       CHECK (tipo IN ('entrada_compra', 'saida_venda', 'entrada_cancelamento', 'ajuste_inventario')),
    CONSTRAINT estoque_movimento_quantidade_ck CHECK (quantidade <> 0),
    CONSTRAINT estoque_movimento_saldo_ck      CHECK (saldo_apos >= 0),
    -- sinal coerente com o tipo: entradas positivas, venda negativa, ajuste de qualquer sinal
    CONSTRAINT estoque_movimento_sinal_ck      CHECK (
        (tipo IN ('entrada_compra', 'entrada_cancelamento') AND quantidade > 0)
        OR (tipo = 'saida_venda' AND quantidade < 0)
        OR tipo = 'ajuste_inventario'
    ),
    -- Todo movimento tem exatamente uma origem. As migrações 007 e 009 refazem este CHECK.
    CONSTRAINT estoque_movimento_origem_ck     CHECK (num_nonnulls(inventario_id) = 1),
    CONSTRAINT estoque_movimento_motivo_ck     CHECK (tipo <> 'ajuste_inventario' OR (motivo IS NOT NULL AND btrim(motivo) <> ''))
);
CREATE INDEX estoque_movimento_produto_idx    ON estoque_movimento (produto_id, criado_em DESC, id DESC);
CREATE INDEX estoque_movimento_inventario_idx ON estoque_movimento (inventario_id);
