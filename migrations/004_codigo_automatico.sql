-- Parte 1: nomes sem acento. Parte 2: código do produto automático (antes chamado de SKU).

-- Parte 1. Nomes passam a ser gravados sem acento (a aplicação já faz isso). Aqui limpa o que já existe.
CREATE FUNCTION sem_acento_tmp(texto text) RETURNS text AS $$
    SELECT translate(
        texto,
        'áàâãäéèêëíìîïóòôõöúùûüçñÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇÑ',
        'aaaaaeeeeiiiiooooouuuucnAAAAAEEEEIIIIOOOOOUUUUCN'
    )
$$ LANGUAGE sql IMMUTABLE;

UPDATE categoria SET nome = sem_acento_tmp(nome) WHERE nome <> sem_acento_tmp(nome);
UPDATE produto   SET nome = sem_acento_tmp(nome) WHERE nome <> sem_acento_tmp(nome);
UPDATE fornecedor SET nome = sem_acento_tmp(nome) WHERE nome <> sem_acento_tmp(nome);
UPDATE cliente   SET nome = sem_acento_tmp(nome) WHERE nome <> sem_acento_tmp(nome);

DROP FUNCTION sem_acento_tmp(text);

-- Parte 2. O produto passa a ter "código": a coluna sku é renomeada e o valor é gerado pelo sistema
-- (sequência crescente) e nunca mais muda. Números de produtos excluídos não voltam: a sequência só avança.
ALTER TABLE produto RENAME COLUMN sku TO codigo;
ALTER TABLE produto RENAME CONSTRAINT produto_sku_uk TO produto_codigo_uk;
ALTER TABLE produto RENAME CONSTRAINT produto_sku_ck TO produto_codigo_ck;

CREATE SEQUENCE produto_codigo_seq;

-- Continua depois do maior código numérico que já exista (0 se não houver).
SELECT setval(
    'produto_codigo_seq',
    COALESCE((SELECT max(codigo::bigint) FROM produto WHERE codigo ~ '^[0-9]{1,18}$'), 0) + 1,
    false
);

ALTER TABLE produto ALTER COLUMN codigo SET DEFAULT nextval('produto_codigo_seq')::text;
ALTER SEQUENCE produto_codigo_seq OWNED BY produto.codigo;

CREATE FUNCTION produto_codigo_imutavel() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'O código do produto não pode ser alterado'
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER produto_codigo_imutavel
    BEFORE UPDATE OF codigo ON produto
    FOR EACH ROW WHEN (OLD.codigo IS DISTINCT FROM NEW.codigo)
    EXECUTE FUNCTION produto_codigo_imutavel();
