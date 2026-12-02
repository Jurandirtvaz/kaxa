# Kaxa

ERP simplificado com PDV para loja de conveniência. Python + Streamlit + PostgreSQL (Supabase), login Google, publicado no Streamlit Community Cloud.

Escopo completo: [Kaxa-Escopo.md](Kaxa-Escopo.md). Guias por etapa: `01-modelagem.md` a `11-entrega-1va.md`.

## Estrutura

```
app.py              ponto de entrada (login + navegação)
kaxa/
  db.py             conexão e transações com o PostgreSQL
  auth.py           usuário logado, perfis e bloqueio de páginas
  repositories/     SQL puro, um módulo por agregado
  services/         regras de negócio (compra, venda, caixa...)
paginas/            telas Streamlit (só interface, chamam services)
migrations/         arquivos SQL versionados: 001_*.sql, 002_*.sql...
scripts/migrate.py  aplica migrações pendentes
docs/               MER, dicionário de dados, decisões
tests/              testes de regras e critérios de aceite
```

Camadas: `paginas` → `services` → `repositories` → banco. A interface nunca escreve SQL e o `st.session_state` nunca é fonte oficial de dados.

## Executar localmente

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .streamlit\secrets.toml.example .streamlit\secrets.toml   # depois preencha
python scripts/migrate.py
streamlit run app.py
```

## Migrações

Cada mudança de schema é um novo arquivo em `migrations/` com número sequencial. Arquivos já aplicados não são editados. `scripts/migrate.py` registra o que foi aplicado na tabela `schema_migrations`.
