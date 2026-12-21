# Codex Control Community

Desenvolvido por **[Bruxo Dev](https://github.com/obruxodosflyers)**.

Painel local para Windows que acompanha cotas reais do Codex, mantém perfis autorizados
separados e permite alternar a conta usada pelo Codex Desktop.

> Projeto comunitário independente, não afiliado nem endossado pela OpenAI. O aplicativo
> não cria, aumenta ou contorna cotas. Use somente contas que você está autorizado a acessar.

## Estado

Beta local em preparação. Não publique builds antes de concluir `RELEASE_CHECKLIST.md`.

## Recursos atuais

- Impacto ambiental por conta: tokens agregados oficiais e estimativas transparentes de energia e água.

- Detecção automática de Plus e Workspace pelo plano oficial retornado pelo Codex.
- Cotas de 5 horas e semanal, histórico real e renovação.
- Perfis protegidos por DPAPI no Windows.
- Troca manual e automática com reserva e rollback.
- Interface local em `127.0.0.1`, sem telemetria.
- Tema premium, cards responsivos, notificações e diagnóstico visual.

## Desenvolvimento

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest -q
.venv\Scripts\codex-control
```

Dados de desenvolvimento ficam em `%LOCALAPPDATA%\CodexControl`. Para testes isolados,
defina `CODEX_CONTROL_DATA` para uma pasta temporária.

## Segurança

Nunca envie `auth.json`, `auth.dpapi`, bancos, logs ou URLs OAuth para issues. Consulte
`SECURITY.md`, `PRIVACY.md` e `THIRD_PARTY_NOTICES.md`.
