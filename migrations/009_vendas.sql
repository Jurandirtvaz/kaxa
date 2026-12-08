-- Vendas (etapa 09): pedido/orçamento, venda, itens com preço e custo históricos, pagamento e cancelamento.
-- Acrescenta as origens `venda_id` e `venda_cancelamento_id` em estoque_movimento, caixa_movimento,
-- titulo (`venda_id`) e titulo_baixa (`venda_cancelamento_id`), refazendo os CHECKs de origem.

CREATE TABLE pedido (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tipo          text        NOT NULL,
    status        text        NOT NULL DEFAULT 'aberto',
    cliente_id    bigint      REFERENCES cliente (id),
    observacao    text,
    criado_por    bigint      NOT NULL REFERENCES usuario (id),
    criado_em     timestamptz NOT NULL DEFAULT now(),
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pedido_tipo_ck   CHECK (tipo IN ('orcamento', 'pedido')),
    CONSTRAINT pedido_status_ck CHECK (status IN ('aberto', 'convertido', 'cancelado'))
);
CREATE INDEX pedido_status_idx  ON pedido (status, criado_em DESC);
CREATE INDEX pedido_cliente_idx ON pedido (cliente_id);

CREATE TABLE pedido_item (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pedido_id      bigint        NOT NULL REFERENCES pedido (id),
    produto_id     bigint        NOT NULL REFERENCES produto (id),
    quantidade     integer       NOT NULL,
    preco_unitario numeric(12,2) NOT NULL,   -- preço cotado
    CONSTRAINT pedido_item_uk            UNIQUE (pedido_id, produto_id),
    CONSTRAINT pedido_item_quantidade_ck CHECK (quantidade > 0),
    CONSTRAINT pedido_item_preco_ck      CHECK (preco_unitario > 0)
);
CREATE INDEX pedido_item_produto_idx ON pedido_item (produto_id);

CREATE TABLE venda (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sessao_id          bigint        NOT NULL REFERENCES caixa_sessao (id),
    cliente_id         bigint        REFERENCES cliente (id),
    pedido_id          bigint        REFERENCES pedido (id),
    status             text          NOT NULL DEFAULT 'concluida',
    total              numeric(12,2) NOT NULL,
    chave_idempotencia uuid          NOT NULL,
    criado_por         bigint        NOT NULL REFERENCES usuario (id),
    concluida_em       timestamptz   NOT NULL DEFAULT now(),
    CONSTRAINT venda_status_ck       CHECK (status IN ('concluida', 'cancelada')),
    CONSTRAINT venda_total_ck        CHECK (total > 0),
    -- duplo clique e reenvio devolvem a mesma venda; um pedido vira no máximo uma venda
    CONSTRAINT venda_chave_uk        UNIQUE (chave_idempotencia),
    CONSTRAINT venda_pedido_uk       UNIQUE (pedido_id)
);
CREATE INDEX venda_sessao_idx   ON venda (sessao_id, concluida_em DESC, id DESC);
CREATE INDEX venda_data_idx     ON venda (concluida_em DESC, id DESC);
CREATE INDEX venda_cliente_idx  ON venda (cliente_id);

CREATE TABLE venda_item (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    venda_id       bigint        NOT NULL REFERENCES venda (id),
    produto_id     bigint        NOT NULL REFERENCES produto (id),
    quantidade     integer       NOT NULL,
    preco_unitario numeric(12,2) NOT NULL,   -- preço histórico
    custo_unitario numeric(12,2),            -- custo do produto no momento da venda (margem e CMV)
    subtotal       numeric(12,2) GENERATED ALWAYS AS (quantidade * preco_unitario) STORED,
    CONSTRAINT venda_item_uk            UNIQUE (venda_id, produto_id),
    CONSTRAINT venda_item_quantidade_ck CHECK (quantidade > 0),
    CONSTRAINT venda_item_preco_ck      CHECK (preco_unitario > 0),
    CONSTRAINT venda_item_custo_ck      CHECK (custo_unitario IS NULL OR custo_unitario >= 0)
);
CREATE INDEX venda_item_produto_idx ON venda_item (produto_id);

CREATE TABLE pagamento (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    venda_id       bigint        NOT NULL REFERENCES venda (id),
    meio           text          NOT NULL,
    valor          numeric(12,2) NOT NULL,
    valor_recebido numeric(12,2),            -- só dinheiro
    troco          numeric(12,2) GENERATED ALWAYS AS (valor_recebido - valor) STORED,
    referencia     text,                     -- NSU, id do Pix
    CONSTRAINT pagamento_venda_uk     UNIQUE (venda_id),      -- um meio por venda
    CONSTRAINT pagamento_meio_ck      CHECK (meio IN ('dinheiro', 'pix', 'cartao')),
    CONSTRAINT pagamento_valor_ck     CHECK (valor > 0),
    -- Em CHECK, comparar com NULL dá NULL e o PostgreSQL aceita a linha: por isso o IS NOT NULL explícito.
    CONSTRAINT pagamento_dinheiro_ck  CHECK (meio <> 'dinheiro' OR (valor_recebido IS NOT NULL AND valor_recebido >= valor)),
    CONSTRAINT pagamento_recebido_ck  CHECK (meio = 'dinheiro' OR valor_recebido IS NULL),
    CONSTRAINT pagamento_referencia_ck CHECK (referencia IS NULL OR btrim(referencia) <> '')
);
CREATE INDEX pagamento_meio_idx ON pagamento (meio);

CREATE TABLE venda_cancelamento (
    id                        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    venda_id                  bigint      NOT NULL REFERENCES venda (id),
    motivo                    text        NOT NULL,
    cancelado_por             bigint      NOT NULL REFERENCES usuario (id),
    cancelado_em              timestamptz NOT NULL DEFAULT now(),
    reembolso_confirmado_por  bigint      REFERENCES usuario (id),
    reembolso_confirmado_em   timestamptz,
    CONSTRAINT venda_cancelamento_venda_uk    UNIQUE (venda_id),   -- impede novo cancelamento
    CONSTRAINT venda_cancelamento_motivo_ck   CHECK (btrim(motivo) <> ''),
    CONSTRAINT venda_cancelamento_reembolso_ck CHECK (num_nonnulls(reembolso_confirmado_por, reembolso_confirmado_em) IN (0, 2))
);

CREATE TRIGGER pedido_atualizado_em BEFORE UPDATE ON pedido FOR EACH ROW EXECUTE FUNCTION set_atualizado_em();

-- ---- origens nas tabelas existentes

-- estoque_movimento: cada tipo tem a sua origem
ALTER TABLE estoque_movimento ADD COLUMN venda_id              bigint REFERENCES venda (id);
ALTER TABLE estoque_movimento ADD COLUMN venda_cancelamento_id bigint REFERENCES venda_cancelamento (id);
ALTER TABLE estoque_movimento DROP CONSTRAINT estoque_movimento_origem_ck;
ALTER TABLE estoque_movimento ADD CONSTRAINT estoque_movimento_origem_ck
    CHECK (num_nonnulls(compra_id, venda_id, venda_cancelamento_id, inventario_id) = 1);
ALTER TABLE estoque_movimento ADD CONSTRAINT estoque_movimento_origem_tipo_ck CHECK (
    (tipo = 'entrada_compra'       AND compra_id IS NOT NULL)
    OR (tipo = 'saida_venda'       AND venda_id IS NOT NULL)
    OR (tipo = 'entrada_cancelamento' AND venda_cancelamento_id IS NOT NULL)
    OR (tipo = 'ajuste_inventario' AND inventario_id IS NOT NULL)
);
CREATE INDEX estoque_movimento_venda_idx ON estoque_movimento (venda_id);
CREATE INDEX estoque_movimento_cancelamento_idx ON estoque_movimento (venda_cancelamento_id);

-- caixa_movimento: venda em dinheiro aponta para a venda; devolução, para o cancelamento
ALTER TABLE caixa_movimento ADD COLUMN venda_id              bigint REFERENCES venda (id);
ALTER TABLE caixa_movimento ADD COLUMN venda_cancelamento_id bigint REFERENCES venda_cancelamento (id);
ALTER TABLE caixa_movimento ADD CONSTRAINT caixa_movimento_origem_ck CHECK (
    (tipo = 'venda_dinheiro'      AND venda_id IS NOT NULL AND venda_cancelamento_id IS NULL)
    OR (tipo = 'devolucao_dinheiro' AND venda_cancelamento_id IS NOT NULL AND venda_id IS NULL)
    OR (tipo IN ('fundo_inicial', 'suprimento', 'sangria') AND venda_id IS NULL AND venda_cancelamento_id IS NULL)
);
-- no máximo uma entrada e uma devolução por venda
CREATE UNIQUE INDEX caixa_movimento_venda_uk         ON caixa_movimento (venda_id) WHERE venda_id IS NOT NULL;
CREATE UNIQUE INDEX caixa_movimento_cancelamento_uk  ON caixa_movimento (venda_cancelamento_id) WHERE venda_cancelamento_id IS NOT NULL;

-- titulo: a venda gera um único título a receber
ALTER TABLE titulo ADD COLUMN venda_id bigint REFERENCES venda (id);
ALTER TABLE titulo ADD CONSTRAINT titulo_venda_uk      UNIQUE (venda_id);
ALTER TABLE titulo ADD CONSTRAINT titulo_venda_tipo_ck CHECK (venda_id IS NULL OR tipo = 'receber');
ALTER TABLE titulo ADD CONSTRAINT titulo_origem_ck     CHECK (num_nonnulls(compra_id, venda_id) <= 1);

-- titulo_baixa: o estorno de uma venda cancelada aponta para o cancelamento
ALTER TABLE titulo_baixa ADD COLUMN venda_cancelamento_id bigint REFERENCES venda_cancelamento (id);
ALTER TABLE titulo_baixa ADD CONSTRAINT titulo_baixa_cancelamento_ck CHECK (venda_cancelamento_id IS NULL OR tipo = 'estorno');
CREATE UNIQUE INDEX titulo_baixa_cancelamento_uk ON titulo_baixa (venda_cancelamento_id) WHERE venda_cancelamento_id IS NOT NULL;

-- ---- rede de segurança caso algum código pule o serviço

-- Pedido que não está aberto não se apaga e seus itens não mudam.
CREATE FUNCTION pedido_so_aberto_exclui() RETURNS trigger AS $$
BEGIN
    IF OLD.status <> 'aberto' THEN
        RAISE EXCEPTION 'Pedido % não está aberto e não pode ser excluído', OLD.id USING ERRCODE = 'check_violation';
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER pedido_exclusao BEFORE DELETE ON pedido FOR EACH ROW EXECUTE FUNCTION pedido_so_aberto_exclui();

CREATE FUNCTION pedido_item_so_em_pedido_aberto() RETURNS trigger AS $$
DECLARE
    situacao text;
BEGIN
    SELECT status INTO situacao FROM pedido WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.pedido_id ELSE NEW.pedido_id END;
    IF situacao IS DISTINCT FROM 'aberto' THEN
        RAISE EXCEPTION 'Os itens só mudam enquanto o pedido está aberto' USING ERRCODE = 'check_violation';
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER pedido_item_aberto BEFORE INSERT OR UPDATE OR DELETE ON pedido_item FOR EACH ROW EXECUTE FUNCTION pedido_item_so_em_pedido_aberto();

-- Venda só nasce em sessão aberta.
CREATE FUNCTION venda_so_em_sessao_aberta() RETURNS trigger AS $$
DECLARE
    situacao text;
BEGIN
    SELECT status INTO situacao FROM caixa_sessao WHERE id = NEW.sessao_id;
    IF situacao IS DISTINCT FROM 'aberta' THEN
        RAISE EXCEPTION 'A sessão de caixa % não está aberta e não aceita vendas', NEW.sessao_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER venda_sessao_aberta BEFORE INSERT ON venda FOR EACH ROW EXECUTE FUNCTION venda_so_em_sessao_aberta();

-- Venda nunca é apagada. A única alteração permitida é concluida -> cancelada; o resto fica como foi gravado.
CREATE FUNCTION venda_registro_imutavel() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Registros de venda não podem ser alterados nem apagados (%)', TG_TABLE_NAME USING ERRCODE = 'check_violation';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER venda_item_imutavel          BEFORE UPDATE OR DELETE ON venda_item          FOR EACH ROW EXECUTE FUNCTION venda_registro_imutavel();
CREATE TRIGGER pagamento_imutavel           BEFORE UPDATE OR DELETE ON pagamento           FOR EACH ROW EXECUTE FUNCTION venda_registro_imutavel();
CREATE TRIGGER venda_cancelamento_imutavel  BEFORE UPDATE OR DELETE ON venda_cancelamento  FOR EACH ROW EXECUTE FUNCTION venda_registro_imutavel();
CREATE TRIGGER venda_exclusao               BEFORE DELETE ON venda                         FOR EACH ROW EXECUTE FUNCTION venda_registro_imutavel();

CREATE FUNCTION venda_so_cancela() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'cancelada' THEN
        RAISE EXCEPTION 'A venda % está cancelada e não pode ser alterada', OLD.id USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status <> 'cancelada'
       OR (NEW.id, NEW.sessao_id, NEW.cliente_id, NEW.pedido_id, NEW.total, NEW.chave_idempotencia, NEW.criado_por, NEW.concluida_em)
          IS DISTINCT FROM
          (OLD.id, OLD.sessao_id, OLD.cliente_id, OLD.pedido_id, OLD.total, OLD.chave_idempotencia, OLD.criado_por, OLD.concluida_em) THEN
        RAISE EXCEPTION 'A venda % só pode mudar de concluída para cancelada', OLD.id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER venda_alteracao BEFORE UPDATE ON venda FOR EACH ROW EXECUTE FUNCTION venda_so_cancela();

-- O cancelamento só entra enquanto a sessão da venda está aberta.
CREATE FUNCTION venda_cancelamento_so_em_sessao_aberta() RETURNS trigger AS $$
DECLARE
    situacao text;
BEGIN
    SELECT s.status INTO situacao FROM venda v JOIN caixa_sessao s ON s.id = v.sessao_id WHERE v.id = NEW.venda_id;
    IF situacao IS DISTINCT FROM 'aberta' THEN
        RAISE EXCEPTION 'A venda só pode ser cancelada durante a sessão de caixa em que ocorreu' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER venda_cancelamento_sessao_aberta BEFORE INSERT ON venda_cancelamento FOR EACH ROW EXECUTE FUNCTION venda_cancelamento_so_em_sessao_aberta();
