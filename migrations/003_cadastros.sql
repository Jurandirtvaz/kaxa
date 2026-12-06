-- Cadastros: categoria, produto, fornecedor e cliente (etapa 05).
-- As FKs de tabelas futuras (estoque, compras, vendas) usam o padrão RESTRICT:
-- registro com histórico não pode ser apagado, só inativado.

CREATE TABLE categoria (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome          text        NOT NULL,
    ativo         boolean     NOT NULL DEFAULT true,
    criado_em     timestamptz NOT NULL DEFAULT now(),
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT categoria_nome_ck CHECK (btrim(nome) <> '')
);
-- "Bebidas", "bebidas" e " Bebidas " são o mesmo nome.
CREATE UNIQUE INDEX categoria_nome_uk ON categoria (lower(btrim(nome)));

CREATE TABLE produto (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    categoria_id   bigint        NOT NULL REFERENCES categoria (id),
    sku            text          NOT NULL,
    codigo_barras  text,
    nome           text          NOT NULL,
    preco_venda    numeric(12,2) NOT NULL,
    estoque_minimo integer       NOT NULL DEFAULT 0,
    ativo          boolean       NOT NULL DEFAULT true,
    criado_em      timestamptz   NOT NULL DEFAULT now(),
    atualizado_em  timestamptz   NOT NULL DEFAULT now(),
    CONSTRAINT produto_sku_uk            UNIQUE (sku),
    CONSTRAINT produto_codigo_barras_uk  UNIQUE (codigo_barras),  -- NULL não conflita
    CONSTRAINT produto_sku_ck            CHECK (sku <> '' AND sku = btrim(sku)),
    CONSTRAINT produto_codigo_barras_ck  CHECK (codigo_barras IS NULL OR (codigo_barras <> '' AND codigo_barras = btrim(codigo_barras))),
    CONSTRAINT produto_nome_ck           CHECK (btrim(nome) <> ''),
    CONSTRAINT produto_preco_ck          CHECK (preco_venda > 0),
    CONSTRAINT produto_estoque_minimo_ck CHECK (estoque_minimo >= 0)
);
CREATE INDEX produto_categoria_idx ON produto (categoria_id);

CREATE TABLE fornecedor (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome          text        NOT NULL,
    documento     text,
    telefone      text,
    email         text,
    ativo         boolean     NOT NULL DEFAULT true,
    criado_em     timestamptz NOT NULL DEFAULT now(),
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fornecedor_documento_uk UNIQUE (documento),
    CONSTRAINT fornecedor_documento_ck CHECK (documento IS NULL OR documento ~ '^([0-9]{11}|[0-9]{14})$'),
    CONSTRAINT fornecedor_nome_ck      CHECK (btrim(nome) <> '')
);

CREATE TABLE cliente (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome          text        NOT NULL,
    documento     text,
    telefone      text,
    email         text,
    ativo         boolean     NOT NULL DEFAULT true,
    criado_em     timestamptz NOT NULL DEFAULT now(),
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT cliente_documento_uk UNIQUE (documento),
    CONSTRAINT cliente_documento_ck CHECK (documento IS NULL OR documento ~ '^([0-9]{11}|[0-9]{14})$'),
    CONSTRAINT cliente_nome_ck      CHECK (btrim(nome) <> '')
);

CREATE TRIGGER categoria_atualizado_em  BEFORE UPDATE ON categoria  FOR EACH ROW EXECUTE FUNCTION set_atualizado_em();
CREATE TRIGGER produto_atualizado_em    BEFORE UPDATE ON produto    FOR EACH ROW EXECUTE FUNCTION set_atualizado_em();
CREATE TRIGGER fornecedor_atualizado_em BEFORE UPDATE ON fornecedor FOR EACH ROW EXECUTE FUNCTION set_atualizado_em();
CREATE TRIGGER cliente_atualizado_em    BEFORE UPDATE ON cliente    FOR EACH ROW EXECUTE FUNCTION set_atualizado_em();
