-- Usuários autenticados pelo Google e seu perfil de acesso (etapas 03 e 04).
-- google_sub é preenchido no primeiro login; até lá o vínculo é pelo e-mail.
CREATE TABLE usuario (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email            text        NOT NULL,
    google_sub       text,
    nome             text        NOT NULL,
    perfil           text        NOT NULL DEFAULT 'operador',
    status           text        NOT NULL DEFAULT 'pendente',
    ultimo_acesso_em timestamptz,
    criado_em        timestamptz NOT NULL DEFAULT now(),
    atualizado_em    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT usuario_email_uk          UNIQUE (email),
    CONSTRAINT usuario_google_sub_uk     UNIQUE (google_sub),
    CONSTRAINT usuario_email_ck          CHECK (email <> '' AND email = lower(btrim(email))),
    CONSTRAINT usuario_nome_ck           CHECK (btrim(nome) <> ''),
    CONSTRAINT usuario_perfil_ck         CHECK (perfil IN ('gestor', 'operador')),
    CONSTRAINT usuario_status_ck         CHECK (status IN ('pendente', 'ativo', 'inativo'))
);

-- Só colunas de cadastro movem atualizado_em; registrar último acesso não conta.
CREATE TRIGGER usuario_atualizado_em
    BEFORE UPDATE OF email, google_sub, nome, perfil, status ON usuario
    FOR EACH ROW EXECUTE FUNCTION set_atualizado_em();
