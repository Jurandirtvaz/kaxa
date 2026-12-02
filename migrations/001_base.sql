-- Função reutilizada pelas tabelas que têm coluna atualizado_em.
-- Uso futuro: CREATE TRIGGER ... BEFORE UPDATE ... EXECUTE FUNCTION set_atualizado_em();
CREATE OR REPLACE FUNCTION set_atualizado_em() RETURNS trigger AS $$
BEGIN
    NEW.atualizado_em := now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;