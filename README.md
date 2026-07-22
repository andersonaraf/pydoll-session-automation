# PuxaTudo com Pydoll

Automacao Python com Pydoll para abrir o navegador, autenticar pelo formulario,
capturar a resposta de autenticacao da Network e reutilizar a sessao em uma
consulta HTTP autorizada.

O Pydoll controla o Chrome diretamente pelo Chrome DevTools Protocol (CDP).
Nao e necessario instalar ChromeDriver.

## Requisitos

- Python 3.10 ou mais recente
- Google Chrome instalado
- Git Bash ou PowerShell no Windows

## 1. Instalar o projeto

### Git Bash

```bash
python -m venv .venv
source .venv/Scripts/activate
python -m pip install --upgrade pip
python -m pip install -e .
```

### PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
```

Se o PowerShell bloquear a ativacao, libere somente a sessao atual:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

## 2. Criar a configuracao

No Git Bash:

```bash
cp .env.example .env
```

No PowerShell:

```powershell
Copy-Item .env.example .env
```

Configure o arquivo `.env`:

```env
# Trecho unico da URL que retorna access_token e expires_in.
AUTH_RESPONSE_URL_FILTER=/trecho-do-endpoint-de-autenticacao
AUTH_RESPONSE_METHOD=POST

# Endpoint chamado depois da autenticacao.
API_URL=https://servidor-autorizado/endpoint

# Opcional: valor exigido pelo contrato da API. Quando preenchido, substitui o
# valor capturado da requisicao de autenticacao.
API_AUTHORIZATION=

# Contexto exigido pela API.
API_ORIGIN=https://origem-autorizada
API_IP=123
API_SYSTEM=tn3-web
API_USER=tn3-web

# Arquivos locais ignorados pelo Git.
TOKEN_CACHE_FILE=token-cache.json
API_OUTPUT_FILE=resultado.json

# true mostra metodo, status, tipo e URL das respostas observadas.
LIST_NETWORK_RESPONSES=false

# false captura/cacheia a autenticacao; true tambem chama API_URL.
RUN_API_REQUEST=true
```

Nunca envie `.env`, `token-cache.json` ou `resultado.json` para o repositorio.
Os tres estao protegidos pelo `.gitignore`.

## 3. Descobrir o filtro da autenticacao

Se ainda nao souber qual resposta devolve o token, use temporariamente:

```env
AUTH_RESPONSE_URL_FILTER=
LIST_NETWORK_RESPONSES=true
RUN_API_REQUEST=false
```

Execute a automacao. O terminal mostrara linhas semelhantes a:

```text
[network] OPTIONS 200 Fetch https://servidor/endpoint
[network] POST 200 Fetch https://servidor/endpoint
```

Escolha um trecho exclusivo da URL do `POST` que devolve `access_token` e
`expires_in`. Depois configure:

```env
AUTH_RESPONSE_URL_FILTER=/trecho-exclusivo
AUTH_RESPONSE_METHOD=POST
LIST_NETWORK_RESPONSES=false
```

O filtro por metodo evita confundir o `POST` com o preflight CORS `OPTIONS`.

## 4. Executar

No Git Bash:

```bash
source .venv/Scripts/activate
puxatudo "https://pagina-inicial" --timeout 60
```

No PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
puxatudo "https://pagina-inicial" --timeout 60
```

O documento sera solicitado de forma oculta no terminal. Tambem e possivel
usar `--document`, mas o valor ficara registrado no historico do shell:

```bash
puxatudo "https://pagina-inicial" --document "SEU_DOCUMENTO" --timeout 60
```

## 5. Fluxo da automacao

Quando nao existe um cache valido, o programa:

1. abre o Chrome;
2. aceita o banner de cookies, quando presente;
3. abre a opcao `Situacao do titulo`;
4. preenche e envia o formulario;
5. observa a Network e ignora o `OPTIONS`;
6. captura `access_token`, `expires_in`, cookies e cabecalhos de sessao;
7. grava a sessao em `token-cache.json`;
8. chama `API_URL` quando `RUN_API_REQUEST=true`;
9. grava a resposta em `resultado.json`.

Quando o cache ainda esta valido, o programa nao abre o navegador. Ele carrega
o token, os cookies e os cabecalhos do JSON e vai diretamente para a consulta.
Existe uma margem de 30 segundos antes da expiracao. Um HTTP 401 invalida o
cache e provoca uma nova autenticacao.

## 6. Cabecalhos da consulta

A consulta envia o token desta forma:

```http
Authorization: Bearer <access_token>
```

Tambem sao enviados `API-Authorization` quando disponivel, cookies, `Origin`,
`Referer`, `Accept`, `Accept-Language`, `Content-Type`, `cpf`, `ip`, `sistema`,
`usuario` e os client hints configurados pelo projeto.

`Host`, `Content-Length` e `Connection` sao calculados automaticamente pelo
cliente HTTP para evitar valores inconsistentes.

## 7. Arquivos gerados

- `token-cache.json`: token, expiracao, cookies e contexto da sessao.
- `resultado.json`: corpo da ultima resposta da API.
- `.env`: configuracao local.

O cache contem credenciais em texto puro. Mantenha-o somente na maquina local,
nao compartilhe o arquivo e remova-o ao encerrar definitivamente a sessao.

## 8. Renovar ou limpar o cache

No Git Bash:

```bash
rm token-cache.json
```

No PowerShell:

```powershell
Remove-Item token-cache.json
```

Na proxima execucao, o navegador sera aberto para gerar uma nova sessao.

## 9. Problemas comuns

### `command not found` no Git Bash

Ative o ambiente usando barras normais:

```bash
source .venv/Scripts/activate
```

### A resposta do token nao foi encontrada

Ative `LIST_NETWORK_RESPONSES=true`, aumente `--timeout` e confirme que
`AUTH_RESPONSE_URL_FILTER` corresponde ao `POST`, nao ao `OPTIONS`.

### HTTP 400

Abra `resultado.json` e compare a requisicao com a chamada autorizada da
documentacao. Confira `API_URL`, `API_ORIGIN`, `API_IP`, documento, cookies e
`API-Authorization`. Apague caches antigos criados antes da captura desses
campos.

### HTTP 401

O token foi rejeitado ou expirou. O programa remove o cache e refaz a
autenticacao; se necessario, remova `token-cache.json` manualmente.

### `Failed to fetch`

Esse erro pertence ao modo de requisicao pelo navegador. A versao atual usa
uma chamada HTTP direta para `API_URL`, evitando bloqueios CORS do `fetch()`.

## Estrutura principal

- `src/puxatudo/main.py`: automacao, captura, cache e consulta.
- `.env.example`: modelo de configuracao.
- `pyproject.toml`: dependencias e comando `puxatudo`.
