-- Caixa (etapa 08): terminal único, sessões (turnos) e movimentos físicos da gaveta.
-- `caixa_movimento` nasce sem `venda_id` e `venda_cancelamento_id`: a migração 009 (vendas) adiciona
-- as duas colunas, o CHECK que liga cada uma ao seu tipo e a FK para a origem.

CREATE TABLE terminal (
    id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome     text   NOT NULL,
    local_id bigint NOT NULL REFERENCES local_estoque (id),
    ativo    boolean NOT NULL DEFAULT true,
    CONSTRAINT terminal_nome_ck CHECK (btrim(nome) <> '')
);
CREATE UNIQUE INDEX terminal_nome_uk ON terminal (lower(btrim(nome)));
-- O escopo prevê um único terminal. Ele já nasce cadastrado, ligado ao local de estoque padrão.
INSERT INTO terminal (nome, local_id) SELECT 'Caixa 1', id FROM local_estoque ORDER BY id LIMIT 1;

CREATE TABLE caixa_sessao (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    terminal_id    bigint        NOT NULL REFERENCES terminal (id),
    status         text          NOT NULL DEFAULT 'aberta',
    fundo_inicial  numeric(12,2) NOT NULL,
    aberta_por     bigint        NOT NULL REFERENCES usuario (id),
    aberta_em      timestamptz   NOT NULL DEFAULT now(),
    fechada_por    bigint        REFERENCES usuario (id),
    fechada_em     timestamptz,
    valor_esperado numeric(12,2),            -- calculado no fechamento: soma dos movimentos
    valor_contado  numeric(12,2),
    diferenca      numeric(12,2),            -- contado - esperado
    CONSTRAINT caixa_sessao_status_ck  CHECK (status IN ('aberta', 'fechada')),
    CONSTRAINT caixa_sessao_fundo_ck   CHECK (fundo_inicial >= 0),
    CONSTRAINT caixa_sessao_contado_ck CHECK (valor_contado IS NULL OR valor_contado >= 0),
    -- aberta não tem dados de fechamento; fechada tem todos, e a diferença é sempre contado - esperado
    CONSTRAINT caixa_sessao_fechamento_ck CHECK (
        (status = 'aberta' AND num_nonnulls(fechada_por, fechada_em, valor_esperado, valor_contado, diferenca) = 0)
        OR (status = 'fechada' AND num_nonnulls(fechada_por, fechada_em, valor_esperado, valor_contado, diferenca) = 5
            AND diferenca = valor_contado - valor_esperado)
    )
);
-- Um caixa aberto por terminal: o banco barra o segundo, mesmo com dois cliques simultâneos.
CREATE UNIQUE INDEX caixa_sessao_aberta_uk ON caixa_sessao (terminal_id) WHERE status = 'aberta';
CREATE INDEX caixa_sessao_abertura_idx ON caixa_sessao (aberta_em DESC, id DESC);

CREATE TABLE caixa_movimento (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sessao_id  bigint        NOT NULL REFERENCES caixa_sessao (id),
    tipo       text          NOT NULL,
    valor      numeric(12,2) NOT NULL,       -- com sinal: + entra na gaveta, - sai
    motivo     text,
    criado_por bigint        NOT NULL REFERENCES usuario (id),
    criado_em  timestamptz   NOT NULL DEFAULT now(),
    CONSTRAINT caixa_movimento_tipo_ck  CHECK (tipo IN ('fundo_inicial', 'venda_dinheiro', 'suprimento', 'sangria', 'devolucao_dinheiro')),
    CONSTRAINT caixa_movimento_valor_ck CHECK (valor <> 0),
    -- sinal coerente com o tipo: sangria e devolução saem da gaveta, os demais entram
    CONSTRAINT caixa_movimento_sinal_ck CHECK (
        (tipo IN ('fundo_inicial', 'venda_dinheiro', 'suprimento') AND valor > 0)
        OR (tipo IN ('sangria', 'devolucao_dinheiro') AND valor < 0)
    ),
    -- suprimento e sangria dizem por quê
    CONSTRAINT caixa_movimento_motivo_ck CHECK (
        tipo NOT IN ('suprimento', 'sangria') OR (motivo IS NOT NULL AND btrim(motivo) <> '')
    )
);
CREATE INDEX caixa_movimento_sessao_idx ON caixa_movimento (sessao_id, criado_em, id);

-- Rede de segurança caso algum código pule o serviço.
-- 1) Sessão fechada rejeita novos movimentos.
CREATE FUNCTION caixa_movimento_so_em_sessao_aberta() RETURNS trigger AS $$
DECLARE
    situacao text;
BEGIN
    SELECT status INTO situacao FROM caixa_sessao WHERE id = NEW.sessao_id;
    IF situacao IS DISTINCT FROM 'aberta' THEN
        RAISE EXCEPTION 'A sessão de caixa % não está aberta e não aceita movimentos', NEW.sessao_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER caixa_movimento_aberta BEFORE INSERT ON caixa_movimento FOR EACH ROW EXECUTE FUNCTION caixa_movimento_so_em_sessao_aberta();

-- 2) Movimento e sessão nunca são apagados; movimento nunca é alterado; sessão fechada é definitiva.
CREATE FUNCTION caixa_registro_imutavel() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Registros de caixa não podem ser alterados nem apagados (%)', TG_TABLE_NAME USING ERRCODE = 'check_violation';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER caixa_movimento_imutavel BEFORE UPDATE OR DELETE ON caixa_movimento FOR EACH ROW EXECUTE FUNCTION caixa_registro_imutavel();
CREATE TRIGGER caixa_sessao_exclusao BEFORE DELETE ON caixa_sessao FOR EACH ROW EXECUTE FUNCTION caixa_registro_imutavel();

CREATE FUNCTION caixa_sessao_fechada_e_final() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'fechada' THEN
        RAISE EXCEPTION 'A sessão de caixa % está fechada e não pode ser alterada', OLD.id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER caixa_sessao_final BEFORE UPDATE ON caixa_sessao FOR EACH ROW EXECUTE FUNCTION caixa_sessao_fechada_e_final();
