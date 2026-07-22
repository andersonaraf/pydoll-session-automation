import argparse
import asyncio
import getpass
import json
import os
import random
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiohttp
from dotenv import load_dotenv
from pydoll.browser import Chrome
from pydoll.protocol.network.events import NetworkEvent


@dataclass(frozen=True)
class Settings:
    auth_url_filter: str
    auth_method: str
    api_url: str
    api_authorization: str
    api_origin: str
    api_ip: str
    api_system: str
    api_user: str
    token_cache_file: Path
    output_file: Path
    list_network: bool
    run_api_request: bool

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        return cls(
            auth_url_filter=os.getenv("AUTH_RESPONSE_URL_FILTER", "").strip(),
            auth_method=os.getenv("AUTH_RESPONSE_METHOD", "POST").strip().upper(),
            api_url=os.getenv("API_URL", "").strip(),
            api_authorization=os.getenv("API_AUTHORIZATION", "").strip(),
            api_origin=os.getenv("API_ORIGIN", "").strip().rstrip("/"),
            api_ip=os.getenv("API_IP", "123").strip() or "123",
            api_system=os.getenv("API_SYSTEM", "tn3-web").strip(),
            api_user=os.getenv("API_USER", "tn3-web").strip(),
            token_cache_file=Path(os.getenv("TOKEN_CACHE_FILE", "token-cache.json")),
            output_file=Path(os.getenv("API_OUTPUT_FILE", "resultado.json")),
            list_network=os.getenv("LIST_NETWORK_RESPONSES", "false").lower()
            in {"1", "true", "yes", "sim"},
            run_api_request=os.getenv("RUN_API_REQUEST", "false").lower()
            in {"1", "true", "yes", "sim"},
        )


@dataclass(frozen=True)
class Token:
    access_token: str
    expires_at: float
    cookies: dict[str, str]
    session_headers: dict[str, str]

    @property
    def valid(self) -> bool:
        return bool(self.access_token) and time.time() < self.expires_at - 30


def load_cached_token(path: Path) -> Token | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        token = Token(
            access_token=str(payload["access_token"]),
            expires_at=float(payload["expires_at"]),
            cookies={str(k): str(v) for k, v in payload.get("cookies", {}).items()},
            session_headers={
                str(k): str(v) for k, v in payload.get("session_headers", {}).items()
            },
        )
        return token if token.valid else None
    except (FileNotFoundError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


def save_token(
    path: Path,
    token_payload: dict[str, Any],
    cookies: dict[str, str],
) -> Token:
    access_token = str(token_payload.get("access_token", ""))
    expires_in = int(token_payload.get("expires_in", 0))
    if not access_token or expires_in <= 0:
        raise ValueError("A resposta selecionada nao contem access_token/expires_in validos.")

    token = Token(
        access_token=access_token,
        expires_at=time.time() + expires_in,
        cookies=cookies,
        session_headers={
            str(k): str(v)
            for k, v in token_payload.get("_session_headers", {}).items()
        },
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "access_token": token.access_token,
                "expires_at": token.expires_at,
                "cookies": token.cookies,
                "session_headers": token.session_headers,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return token


async def human_pause(minimum: float = 1.2, maximum: float = 2.8) -> None:
    await asyncio.sleep(random.uniform(minimum, maximum))


async def accept_cookies(tab: Any) -> None:
    """Aceita o banner de cookies quando ele estiver presente."""
    button = await tab.find(
        tag_name="button",
        text="Aceitar todos",
        timeout=8,
        raise_exc=False,
    )
    if button is None:
        print("Banner de cookies nao encontrado; continuando.")
        return

    await button.scroll_into_view()
    await human_pause(0.8, 1.8)
    await button.click(humanize=True)
    await human_pause(1.0, 2.2)
    print("Cookies aceitos.")


async def capture_auth_token(
    tab: Any,
    url_filter: str,
    auth_method: str,
    list_network: bool,
    ready: asyncio.Event,
) -> dict[str, Any]:
    if not url_filter and not list_network:
        raise ValueError(
            "Defina AUTH_RESPONSE_URL_FILTER ou ative LIST_NETWORK_RESPONSES no .env."
        )

    loop = asyncio.get_running_loop()
    result: asyncio.Future[dict[str, Any]] = loop.create_future()
    candidates: dict[str, tuple[str, dict[str, str]]] = {}
    requests: dict[str, tuple[str, str, dict[str, str]]] = {}

    async def on_request(event: dict[str, Any]) -> None:
        params = event["params"]
        request = params["request"]
        request_headers = {
            str(name).lower(): str(value)
            for name, value in request.get("headers", {}).items()
        }
        requests[params["requestId"]] = (
            str(request.get("method", "")).upper(),
            str(request.get("url", "")),
            request_headers,
        )

    async def on_response(event: dict[str, Any]) -> None:
        params = event["params"]
        response = params["response"]
        url = response.get("url", "")
        method, request_url, request_headers = requests.get(
            params["requestId"], ("?", url, {})
        )
        if list_network:
            print(
                f"[network] {method} {int(response.get('status', 0))} "
                f"{params.get('type', '?')} {url}"
            )
        if url_filter and url_filter in request_url and method == auth_method:
            allowed = {
                "accept-language",
                "api-authorization",
                "ip",
                "origin",
                "referer",
                "user-agent",
            }
            session_headers = {
                name: value
                for name, value in request_headers.items()
                if name in allowed
            }
            candidates[params["requestId"]] = (url, session_headers)

    async def on_finished(event: dict[str, Any]) -> None:
        request_id = event["params"]["requestId"]
        if request_id not in candidates or result.done():
            return
        try:
            body = await tab.get_network_response_body(request_id)
            payload = json.loads(body)
            if isinstance(payload, dict) and payload.get("access_token"):
                payload["_session_headers"] = candidates[request_id][1]
                result.set_result(payload)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            return

    await tab.enable_network_events()
    await tab.on(NetworkEvent.REQUEST_WILL_BE_SENT, on_request)
    await tab.on(NetworkEvent.RESPONSE_RECEIVED, on_response)
    await tab.on(NetworkEvent.LOADING_FINISHED, on_finished)
    ready.set()
    return await result


async def submit_login(tab: Any, document: str) -> None:
    await human_pause(1.8, 3.5)
    situation_link = await tab.find(
        tag_name="a",
        timeout=20,
        **{"href": "#/atendimento-eleitor/consultar-situacao-titulo-eleitor"},
    )
    await situation_link.scroll_into_view()
    await human_pause(0.8, 1.7)
    await situation_link.click(humanize=True)
    await human_pause(1.5, 3.2)

    field = await tab.find(
        id="titulo-cpf-nome",
        timeout=5,
        raise_exc=False,
    )
    if field is None:
        print("Primeiro clique nao abriu o formulario; tentando novamente pelo DOM...")
        await situation_link.execute_script("this.click()")
        await human_pause(1.5, 3.2)
        field = await tab.find(id="titulo-cpf-nome", timeout=20)

    print("Opcao 'Situacao do titulo' selecionada e formulario aberto.")
    await human_pause(0.7, 1.8)
    await field.type_text(document, humanize=True)
    await human_pause(1.2, 2.7)

    submit = await tab.find(tag_name="button", timeout=20, **{"data-cy": "bt-entrar"})
    await submit.click(humanize=True)
    print("Formulario enviado. Aguardando autenticacao...")


async def call_api(settings: Settings, document: str, token: Token) -> int:
    if not settings.api_url:
        print("API_URL nao configurada; consulta nao executada.")
        return 0

    headers = {
        "Authorization": f"Bearer {token.access_token}",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        "Content-Type": "application/json",
        "cpf": document,
        "sistema": settings.api_system,
        "usuario": settings.api_user,
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-site",
        "sec-ch-ua": '"Not;A=Brand";v="8", "Chromium";v="150", "Google Chrome";v="150"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
    }
    headers.update(token.session_headers)
    if settings.api_origin:
        headers["Origin"] = settings.api_origin
        headers["Referer"] = f"{settings.api_origin}/"
    if settings.api_ip:
        headers["ip"] = settings.api_ip
    if token.cookies:
        headers["Cookie"] = "; ".join(
            f"{name}={value}" for name, value in token.cookies.items()
        )
    if settings.api_authorization:
        headers["API-Authorization"] = settings.api_authorization
    try:
        timeout = aiohttp.ClientTimeout(total=30)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                settings.api_url,
                json={},
                headers=headers,
            ) as response:
                status = response.status
                body = await response.text()
    except (aiohttp.ClientError, TimeoutError) as exc:
        raise RuntimeError(
            "A API nao devolveu uma resposta HTTP. Confira API_URL e sua conexao."
        ) from exc
    print(f"Consulta concluida com HTTP {status}.")

    if status == 401:
        settings.token_cache_file.unlink(missing_ok=True)
        print("Token rejeitado e cache invalidado; execute novamente para autenticar.")
        return 401

    try:
        output: Any = json.loads(body)
    except (json.JSONDecodeError, TypeError, ValueError):
        output = {"status": status, "body": body}
    settings.output_file.write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Resultado salvo em {settings.output_file}.")
    return status


async def get_new_token(
    tab: Any,
    settings: Settings,
    document: str,
    timeout: float,
) -> Token:
    ready = asyncio.Event()
    capture_task = asyncio.create_task(
        capture_auth_token(
            tab,
            settings.auth_url_filter,
            settings.auth_method,
            settings.list_network,
            ready,
        )
    )
    await asyncio.wait_for(ready.wait(), timeout=10)
    await submit_login(tab, document)
    try:
        payload = await asyncio.wait_for(capture_task, timeout=timeout)
    except TimeoutError as exc:
        capture_task.cancel()
        raise TimeoutError(
            "A resposta configurada nao apareceu. Ative "
            "LIST_NETWORK_RESPONSES=true para descobrir sua URL."
        ) from exc

    browser_cookies = await tab.get_cookies()
    cookies = {
        str(cookie["name"]): str(cookie["value"])
        for cookie in browser_cookies
        if cookie.get("name") and cookie.get("value")
    }
    token = save_token(settings.token_cache_file, payload, cookies)
    print("Token recebido e salvo no cache local ignorado pelo Git.")
    return token


async def run_automation(url: str, document: str | None, timeout: float) -> None:
    settings = Settings.from_env()
    document = document or getpass.getpass("CPF ou titulo eleitoral: ").strip()
    if not document:
        raise ValueError("Informe um CPF ou titulo eleitoral.")

    token = load_cached_token(settings.token_cache_file)
    if token:
        print("Token valido carregado do cache local; navegador nao sera aberto.")
        if not settings.run_api_request:
            print("Consulta da API desativada (RUN_API_REQUEST=false).")
            return
        if token.cookies:
            status = await call_api(settings, document, token)
            if status != 401:
                return
        else:
            print("Cache antigo nao possui cookies; renovando a sessao uma vez...")

    async with Chrome() as browser:
        tab = await browser.start()
        await tab.go_to(url)
        await accept_cookies(tab)
        token = await get_new_token(tab, settings, document, timeout)

        if not settings.run_api_request:
            print("Token pronto no cache. Consulta da API desativada.")
            return
        await call_api(settings, document, token)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Autentica e realiza uma consulta autorizada.")
    parser.add_argument("url", help="URL da pagina inicial")
    parser.add_argument(
        "--document",
        help="Documento da propria autenticacao; se omitido, sera solicitado",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=45,
        help="Tempo maximo para receber a autenticacao (padrao: 45)",
    )
    return parser.parse_args()


def run() -> None:
    args = parse_args()
    asyncio.run(run_automation(args.url, args.document, args.timeout))


if __name__ == "__main__":
    run()
