# Codex Control Community

Desenvolvido por **[Bruxo Dev](https://github.com/obruxodosflyers)**.

Painel local para Windows que acompanha cotas reais do Codex, mantém perfis autorizados
separados e permite alternar a conta usada pelo Codex Desktop.

> Projeto comunitário independente, não afiliado nem endossado pela OpenAI. O aplicativo
> não cria, aumenta ou contorna cotas. Use somente contas que você está autorizado a acessar.

![Dashboard do Codex Control com dados de demonstração](docs/screenshots/dashboard.png)

## Principais recursos

- Cotas confirmadas de 5 horas e semanal, com renovação em tempo real.
- Contas livres, críticas e aguardando apresentadas como categorias exclusivas.
- Troca manual e automática considerando as duas cotas e a reserva configurada.
- Alternância oficial entre Plus/Pessoal e Workspace quando ambos estão disponíveis.
- Retomada experimental de conversas após a troca de conta.
- Perfis isolados e credenciais protegidas com DPAPI no Windows.
- Histórico de saldo, consumo e contas arquivadas sem preservar suas credenciais.
- Tokens agregados e estimativas transparentes de energia, água e equivalente em API.
- Interface responsiva, notificações locais e funcionamento em segundo plano.
- Sem telemetria e sem servidor de credenciais mantido pelo projeto.

## Requisitos

- Windows 10 ou Windows 11.
- Codex CLI oficial instalado e acessível no `PATH`.
- Codex Desktop para troca e retomada integradas.
- Python 3.11–3.13 somente para executar pelo código-fonte.

## Instalação pelo código-fonte

```powershell
git clone https://github.com/obruxodosflyers/codex-control-community.git
cd codex-control-community
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\codex-control
```

Os dados ficam em `%LOCALAPPDATA%\CodexControl`. Para testes isolados, defina
`CODEX_CONTROL_DATA` para uma pasta temporária.

## Primeiros passos

1. Abra o Codex Control.
2. Clique em **Adicionar conta**.
3. Conclua o login apenas na página oficial aberta pelo Codex.
4. Repita para cada conta autorizada.
5. Configure a reserva e a automação em **Configurações**.
6. Use **Usar no Codex** para ativar uma conta manualmente.

Quando o mesmo login possuir contexto pessoal e Workspace, o menu de três pontos mostra a
opção de troca. O plano e as cotas são consultados novamente depois da alteração.

## Como a automação escolhe a conta

O painel considera a menor disponibilidade entre a janela de 5 horas e a semanal. A conta
ativa aparece primeiro. Contas abaixo da reserva configurada não são escolhidas como destino
automático. A retomada de conversa é experimental e depende do suporte da versão instalada
do Codex; aprovações e respostas continuam sob controle do usuário.

## Privacidade e segurança

- A interface atende somente em `127.0.0.1` e usa uma chave aleatória por sessão.
- Cofres de perfil são protegidos com DPAPI para o usuário atual do Windows.
- O aplicativo conversa com o Codex CLI/App Server instalado localmente.
- Não envie OAuth, `auth.json`, `auth.dpapi`, bancos ou logs em issues públicas.
- Excluir uma conta remove sua credencial; o resumo histórico pode permanecer arquivado.

Consulte [PRIVACY.md](PRIVACY.md) e [SECURITY.md](SECURITY.md).

## Dados de consumo

Quando o Codex fornece tokens agregados oficiais, o painel os apresenta por conta. Se esse
total estiver indisponível, pode usar somente contadores numéricos de sessões locais
associáveis à conta. Prompts, respostas, ferramentas e nomes de projeto não entram no cálculo.

Energia, água e equivalente em API são **estimativas de referência**, não medições nem cobranças
da assinatura. Os fatores e preços usados ficam documentados no código.

## Desenvolvimento e testes

```powershell
.venv\Scripts\python -m ruff check src tests
.venv\Scripts\python -m pytest -q
```

O CI executa Python 3.11, 3.12 e 3.13 em Windows e Linux. Consulte
[CONTRIBUTING.md](CONTRIBUTING.md) antes de enviar uma alteração.

## Estado do projeto

Beta pública em preparação. Os primeiros pacotes serão publicados como **prerelease** e sem
assinatura de código. Confira sempre o arquivo `SHA256SUMS.txt` do release.

Consulte [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) para as validações ainda pendentes.

## Licença

Código distribuído sob a licença [MIT](LICENSE). Licenças de componentes de terceiros estão em
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) e na pasta [`licenses`](licenses/).
