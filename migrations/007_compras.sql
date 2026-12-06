-- Compras e base financeira (etapa 07).
-- Compra aberta = pedido ao fornecedor: não mexe em estoque nem gera título. O recebimento
-- grava, numa única transação, as entradas de estoque e o título a pagar.
-- `titulo` nasce sem `venda_id` e `titulo_baixa` sem `venda_cancelamento_id`; a migração 009 os adiciona.

CREATE TABLE compra (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fornecedor_id bigint      NOT NULL REFERENCES fornecedor (id),
    status        text        NOT NULL DEFAULT 'aberta',
    vencimento    date        NOT NULL,
    total         numeric(12,2),            -- fixado no recebimento
    observacao    text,
    criado_por    bigint      NOT NULL REFERENCES usuario (id),
    criado_em     timestamptz NOT NULL DEFAULT now(),
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    recebido_por  bigint      REFERENCES usuario (id),
    recebido_em   timestamptz,
    CONSTRAINT compra_status_ck   CHECK (status IN ('aberta', 'recebida', 'cancelada')),
    CONSTRAINT compra_total_ck    CHECK (total IS NULL OR total > 0),
    CONSTRAINT compra_recebida_ck CHECK (status <> 'recebida' OR (recebido_em IS NOT NULL AND recebido_por IS NOT NULL AND total IS NOT NULL))
);
CREATE INDEX compra_fornecedor_idx ON compra (fornecedor_id, status);

CREATE TABLE compra_item (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    compra_id      bigint        NOT NULL REFERENCES compra (id),
    produto_id     bigint        NOT NULL REFERENCES produto (id),
    quantidade     integer       NOT NULL,
    custo_unitario numeric(12,2) NOT NULL,  -- custo histórico
    CONSTRAINT compra_item_uk            UNIQUE (compra_id, produto_id),
    CONSTRAINT compra_item_quantidade_ck CHECK (quantidade > 0),
    CONSTRAINT compra_item_custo_ck      CHECK (custo_unitario >= 0)
);
CREATE INDEX compra_item_produto_idx ON compra_item (produto_id);

CREATE TABLE categoria_financeira (
    id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome  text    NOT NULL,
    tipo  text    NOT NULL,
    ativo boolean NOT NULL DEFAULT true,
    CONSTRAINT categoria_financeira_tipo_ck CHECK (tipo IN ('pagar', 'receber')),
    CONSTRAINT categoria_financeira_nome_ck CHECK (btrim(nome) <> ''),
    -- permite a FK composta de titulo: conta a pagar não recebe categoria de receita
    CONSTRAINT categoria_financeira_id_tipo_uk UNIQUE (id, tipo)
);
CREATE UNIQUE INDEX categoria_financeira_nome_uk ON categoria_financeira (lower(btrim(nome)));
INSERT INTO categoria_financeira (nome, tipo) VALUES
    ('Compra de mercadorias', 'pagar'),
    ('Aluguel', 'pagar'),
    ('Energia', 'pagar'),
    ('Agua', 'pagar'),
    ('Internet e telefone', 'pagar'),
    ('Salarios', 'pagar'),
    ('Impostos e taxas', 'pagar'),
    ('Outras despesas', 'pagar'),
    ('Venda de mercadorias', 'receber'),
    ('Outras receitas', 'receber');

CREATE TABLE titulo (
    id                    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tipo                  text          NOT NULL,
    status                text          NOT NULL DEFAULT 'aberto',
    categoria_financeira_id bigint      NOT NULL,
    descricao             text          NOT NULL,
    valor                 numeric(12,2) NOT NULL,
    vencimento            date          NOT NULL,
    compra_id             bigint        REFERENCES compra (id),
    fornecedor_id         bigint        REFERENCES fornecedor (id),
    cliente_id            bigint        REFERENCES cliente (id),
    criado_por            bigint        NOT NULL REFERENCES usuario (id),
    criado_em             timestamptz   NOT NULL DEFAULT now(),
    atualizado_em         timestamptz   NOT NULL DEFAULT now(),
    CONSTRAINT titulo_tipo_ck        CHECK (tipo IN ('pagar', 'receber')),
    CONSTRAINT titulo_status_ck      CHECK (status IN ('aberto', 'liquidado', 'cancelado', 'estornado')),
    CONSTRAINT titulo_descricao_ck   CHECK (btrim(descricao) <> ''),
    CONSTRAINT titulo_valor_ck       CHECK (valor > 0),
    -- um título por origem: repetir o recebimento não duplica a conta
    CONSTRAINT titulo_compra_uk      UNIQUE (compra_id),
    CONSTRAINT titulo_compra_tipo_ck CHECK (compra_id IS NULL OR tipo = 'pagar'),
    CONSTRAINT titulo_fornecedor_ck  CHECK (fornecedor_id IS NULL OR tipo = 'pagar'),
    CONSTRAINT titulo_cliente_ck     CHECK (cliente_id IS NULL OR tipo = 'receber'),
    CONSTRAINT titulo_categoria_fk   FOREIGN KEY (categoria_financeira_id, tipo)
        REFERENCES categoria_financeira (id, tipo)
);
CREATE INDEX titulo_fornecedor_idx ON titulo (fornecedor_id, status);
CREATE INDEX titulo_cliente_idx    ON titulo (cliente_id, status);
CREATE INDEX titulo_vencimento_idx ON titulo (status, vencimento);

CREATE TABLE titulo_baixa (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    titulo_id     bigint        NOT NULL REFERENCES titulo (id),
    tipo          text          NOT NULL,
    valor         numeric(12,2) NOT NULL,   -- sempre positivo
    ocorrido_em   timestamptz   NOT NULL,   -- data do evento financeiro
    observacao    text,
    registrado_por bigint       NOT NULL REFERENCES usuario (id),
    registrado_em timestamptz   NOT NULL DEFAULT now(),
    CONSTRAINT titulo_baixa_tipo_ck  CHECK (tipo IN ('baixa', 'estorno')),
    CONSTRAINT titulo_baixa_valor_ck CHECK (valor > 0)
);
-- quitação integral: no máximo uma baixa e um estorno por título
CREATE UNIQUE INDEX titulo_baixa_unica_uk   ON titulo_baixa (titulo_id) WHERE tipo = 'baixa';
CREATE UNIQUE INDEX titulo_baixa_estorno_uk ON titulo_baixa (titulo_id) WHERE tipo = 'estorno';

CREATE TRIGGER compra_atualizado_em  BEFORE UPDATE ON compra  FOR EACH ROW EXECUTE FUNCTION set_atualizado_em();
CREATE TRIGGER titulo_atualizado_em  BEFORE UPDATE ON titulo  FOR EACH ROW EXECUTE FUNCTION set_atualizado_em();

-- Rede de segurança caso algum código pule o serviço: documento que não está aberto não se apaga
-- e seus itens não mudam.
CREATE FUNCTION compra_so_aberta_exclui() RETURNS trigger AS $$
BEGIN
    IF OLD.status <> 'aberta' THEN
        RAISE EXCEPTION 'Compra % não está aberta e não pode ser excluída', OLD.id USING ERRCODE = 'check_violation';
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER compra_exclusao BEFORE DELETE ON compra FOR EACH ROW EXECUTE FUNCTION compra_so_aberta_exclui();

CREATE FUNCTION compra_item_so_em_compra_aberta() RETURNS trigger AS $$
DECLARE
    situacao text;
BEGIN
    SELECT status INTO situacao FROM compra WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.compra_id ELSE NEW.compra_id END;
    IF situacao IS DISTINCT FROM 'aberta' THEN
        RAISE EXCEPTION 'Os itens só mudam enquanto a compra está aberta' USING ERRCODE = 'check_violation';
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER compra_item_aberta BEFORE INSERT OR UPDATE OR DELETE ON compra_item FOR EACH ROW EXECUTE FUNCTION compra_item_so_em_compra_aberta();

-- Origem "compra" no movimento de estoque.
ALTER TABLE estoque_movimento ADD COLUMN compra_id bigint REFERENCES compra (id);
ALTER TABLE estoque_movimento DROP CONSTRAINT estoque_movimento_origem_ck;
ALTER TABLE estoque_movimento ADD CONSTRAINT estoque_movimento_origem_ck CHECK (num_nonnulls(compra_id, inventario_id) = 1);
CREATE INDEX estoque_movimento_compra_idx ON estoque_movimento (compra_id);
