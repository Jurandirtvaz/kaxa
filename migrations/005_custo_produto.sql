-- Custo atual do produto (preço de compra). Opcional: o gestor informa no cadastro e, a partir do
-- módulo de compras, o recebimento atualiza este valor. O histórico de custos fica em compra_item.custo_unitario.
ALTER TABLE produto ADD COLUMN custo numeric(12,2);
ALTER TABLE produto ADD CONSTRAINT produto_custo_ck CHECK (custo IS NULL OR custo >= 0);
