from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import platform
import random
import shutil
import subprocess
import tempfile
from typing import Any, Protocol

import httpx


@dataclass(frozen=True, slots=True)
class TokenSet:
    access_token: str
    refresh_token: str
    fingerprint: str


class TokenStore(Protocol):
    async def load(self) -> TokenSet | None:
        ...

    async def save(self, tokens: TokenSet) -> None:
        ...

    async def delete(self) -> None:
        ...


class TokenProvider(Protocol):
    async def get_token(self) -> str | None:
        ...

    async def on_token_rejected(self, rejected_token: str) -> None:
        ...


class StaticTokenProvider:
    def __init__(self, token: str) -> None:
        self._token: str | None = token

    async def get_token(self) -> str | None:
        return self._token

    async def on_token_rejected(self, rejected_token: str) -> None:
        if self._token == rejected_token:
            self._token = None


class FileTokenStore:
    def __init__(self, file_path: str | os.PathLike[str]) -> None:
        self.file_path = Path(file_path)

    async def load(self) -> TokenSet | None:
        if not self.file_path.exists():
            return None
        try:
            data = json.loads(await asyncio.to_thread(self.file_path.read_text, encoding="utf-8"))
            return TokenSet(
                access_token=data["access_token"],
                refresh_token=data["refresh_token"],
                fingerprint=data["fingerprint"],
            )
        except Exception:
            return None

    async def save(self, tokens: TokenSet) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.file_path.with_name(self.file_path.name + ".tmp")
        payload = json.dumps(asdict(tokens), separators=(",", ":"))
        try:
            await asyncio.to_thread(tmp_path.write_text, payload, encoding="utf-8")
            await asyncio.to_thread(os.replace, tmp_path, self.file_path)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    async def delete(self) -> None:
        try:
            await asyncio.to_thread(self.file_path.unlink)
        except FileNotFoundError:
            pass


class SecureTokenStore:
    def __init__(self, service_name: str = "Yllibed.TenantCloudClient", account_key: str = "default") -> None:
        self.service_name = service_name
        self.account_key = account_key

    @staticmethod
    def is_supported() -> bool:
        try:
            import keyring  # noqa: F401
        except ImportError:
            return False
        return True

    async def load(self) -> TokenSet | None:
        try:
            import keyring

            payload = await asyncio.to_thread(keyring.get_password, self.service_name, self.account_key)
            if not payload:
                return None
            data = json.loads(payload)
            return TokenSet(data["access_token"], data["refresh_token"], data["fingerprint"])
        except Exception:
            return None

    async def save(self, tokens: TokenSet) -> None:
        import keyring

        payload = json.dumps(asdict(tokens), separators=(",", ":"))
        await asyncio.to_thread(keyring.set_password, self.service_name, self.account_key, payload)

    async def delete(self) -> None:
        try:
            import keyring

            await asyncio.to_thread(keyring.delete_password, self.service_name, self.account_key)
        except Exception:
            pass


@dataclass(slots=True)
class CdpTokenProviderOptions:
    debug_port: int = 9222
    allow_interactive_login: bool = False
    tenantcloud_app_url: str = "https://app.tenantcloud.com"
    tenantcloud_api_url: str = "https://api.tenantcloud.com"
    token_store: TokenStore | None = None
    browser_executable_path: str | None = None
    websocket_timeout: float = 10.0
    discovery_timeout: float = 5.0


class CdpTokenProvider:
    def __init__(
        self,
        options: CdpTokenProviderOptions | None = None,
        *,
        token_store: TokenStore | None = None,
        allow_interactive_login: bool | None = None,
        debug_port: int | None = None,
        browser_executable_path: str | None = None,
    ) -> None:
        self.options = options or CdpTokenProviderOptions()
        if token_store is not None:
            self.options.token_store = token_store
        if allow_interactive_login is not None:
            self.options.allow_interactive_login = allow_interactive_login
        if debug_port is not None:
            self.options.debug_port = debug_port
        if browser_executable_path is not None:
            self.options.browser_executable_path = browser_executable_path
        self._cached: TokenSet | None = None
        self._lock = asyncio.Lock()
        self._browser_process: subprocess.Popen[Any] | None = None

    async def get_token(self) -> str | None:
        async with self._lock:
            tokens = await self._get_tokens()
            return tokens.access_token if tokens else None

    async def on_token_rejected(self, rejected_token: str) -> None:
        async with self._lock:
            if self._cached and self._cached.access_token == rejected_token:
                refreshed = await self._refresh(self._cached)
                self._cached = refreshed
                if refreshed:
                    await self._persist(refreshed)

    async def _get_tokens(self) -> TokenSet | None:
        if self._cached and not _is_expired_or_expiring(self._cached.access_token):
            return self._cached

        stored = await self._load_and_refresh_from_store()
        if stored:
            self._cached = stored
            return stored

        extracted = await self._extract_from_browser(self.options.debug_port)
        if extracted:
            self._cached = extracted
            await self._persist(extracted)
            return extracted

        if self.options.allow_interactive_login:
            interactive = await self._interactive_login()
            if interactive:
                self._cached = interactive
                await self._persist(interactive)
                return interactive

        return None

    async def _load_and_refresh_from_store(self) -> TokenSet | None:
        if not self.options.token_store:
            return None
        try:
            stored = await self.options.token_store.load()
            if not stored:
                return None
            if not _is_expired_or_expiring(stored.access_token):
                return stored
            refreshed = await self._refresh(stored)
            if refreshed:
                await self._persist(refreshed)
            return refreshed
        except Exception:
            return None

    async def _persist(self, tokens: TokenSet) -> None:
        if self.options.token_store:
            await self.options.token_store.save(tokens)

    async def _refresh(self, current: TokenSet) -> TokenSet | None:
        try:
            async with httpx.AsyncClient(base_url=self.options.tenantcloud_api_url) as client:
                response = await client.post(
                    "/auth/token",
                    json={
                        "grant_type": "refresh_token",
                        "fingerprint": current.fingerprint,
                        "refresh_token": current.refresh_token,
                    },
                    headers={
                        "Authorization": f"Bearer {current.access_token}",
                        "Accept": "application/json",
                        "X-Requested-With": "XMLHttpRequest",
                    },
                )
            if not 200 <= response.status_code < 300:
                return None
            data = response.json()
            access_token = data.get("access_token")
            refresh_token = data.get("refresh_token")
            if not access_token or not refresh_token:
                return None
            return TokenSet(access_token, refresh_token, current.fingerprint)
        except Exception:
            return None

    async def _extract_from_browser(self, port: int) -> TokenSet | None:
        try:
            ws_url = await find_tenantcloud_target(
                port,
                self.options.tenantcloud_app_url,
                self.options.discovery_timeout,
            )
            if not ws_url:
                return None
            return await self._extract_tokens_via_cdp(ws_url)
        except Exception:
            return None

    async def _extract_tokens_via_cdp(self, ws_url: str) -> TokenSet | None:
        connection = CdpConnection(self.options.websocket_timeout)
        async with connection:
            await connection.connect(ws_url)
            access_token = await _evaluate_string(connection, "JSON.parse(localStorage.getItem('access_token'))")
            fingerprint = await _evaluate_string(connection, "JSON.parse(localStorage.getItem('fingerprint'))")
            cookies = await connection.send(
                "Network.getCookies",
                {"urls": [self.options.tenantcloud_api_url, self.options.tenantcloud_app_url]},
            )
            refresh_token = None
            for cookie in (cookies or {}).get("cookies", []):
                if cookie.get("name") == "tc_refresh_token" and cookie.get("value"):
                    refresh_token = cookie["value"]
                    break
            if not access_token or not fingerprint or not refresh_token:
                return None
            return TokenSet(access_token, refresh_token, fingerprint)

    async def _interactive_login(self) -> TokenSet | None:
        browser_path = self.options.browser_executable_path or find_chromium_browser()
        if not browser_path:
            return None
        port = random.randint(10000, 60000)
        profile_dir = tempfile.mkdtemp(prefix=f"tc-cdp-{port}-")
        try:
            login_url = self.options.tenantcloud_app_url.rstrip("/") + "/login"
            self._browser_process = subprocess.Popen(
                [
                    browser_path,
                    f"--remote-debugging-port={port}",
                    f"--app={login_url}",
                    f"--user-data-dir={profile_dir}",
                    "--no-first-run",
                    "--disable-extensions",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            await asyncio.sleep(2)
            return await self._poll_for_login(port)
        except Exception:
            return None
        finally:
            if self._browser_process and self._browser_process.poll() is None:
                self._browser_process.terminate()
            shutil.rmtree(profile_dir, ignore_errors=True)

    async def _poll_for_login(self, port: int) -> TokenSet | None:
        deadline = asyncio.get_running_loop().time() + 300
        while asyncio.get_running_loop().time() < deadline:
            tokens = await self._extract_from_browser(port)
            if tokens:
                return tokens
            await asyncio.sleep(1.5)
        return None


class CdpConnection:
    def __init__(self, timeout: float = 10.0) -> None:
        self.timeout = timeout
        self._ws: Any = None
        self._next_id = 0

    async def __aenter__(self) -> "CdpConnection":
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        if self._ws is not None:
            await self._ws.close()

    async def connect(self, ws_url: str) -> None:
        try:
            import websockets
        except ImportError as exc:
            raise RuntimeError("CDP auth requires the 'websockets' package") from exc
        self._ws = await asyncio.wait_for(websockets.connect(ws_url), timeout=self.timeout)

    async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        if self._ws is None:
            raise RuntimeError("CDP connection is not open")
        self._next_id += 1
        request_id = self._next_id
        await self._ws.send(json.dumps({"id": request_id, "method": method, "params": params or {}}))
        while True:
            raw = await asyncio.wait_for(self._ws.recv(), timeout=30)
            message = json.loads(raw)
            if message.get("id") != request_id:
                continue
            if "error" in message:
                raise RuntimeError(f"CDP error {message['error']}")
            return message.get("result")


async def find_tenantcloud_target(port: int, app_url: str, timeout: float = 5.0) -> str | None:
    app_host = httpx.URL(app_url).host or "app.tenantcloud.com"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(f"http://localhost:{port}/json")
        response.raise_for_status()
        for target in response.json():
            url = target.get("url") or ""
            ws_url = target.get("webSocketDebuggerUrl")
            target_host = httpx.URL(url).host if url else None
            if target.get("type", "").lower() == "page" and ws_url and target_host and target_host.endswith(app_host):
                return ws_url
    except Exception:
        return None
    return None


def find_chromium_browser() -> str | None:
    system = platform.system()
    if system == "Darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "/Applications/Vivaldi.app/Contents/MacOS/Vivaldi",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
        return next((path for path in candidates if Path(path).exists()), None)
    if system == "Windows":
        roots = [os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")]
        suffixes = [
            "Google\\Chrome\\Application\\chrome.exe",
            "Microsoft\\Edge\\Application\\msedge.exe",
            "BraveSoftware\\Brave-Browser\\Application\\brave.exe",
            "Vivaldi\\Application\\vivaldi.exe",
        ]
        for root in [r for r in roots if r]:
            for suffix in suffixes:
                path = str(Path(root) / suffix)
                if Path(path).exists():
                    return path
        return None
    for command in ["google-chrome", "chromium-browser", "chromium", "microsoft-edge-stable", "brave-browser"]:
        path = shutil.which(command)
        if path:
            return path
    return None


async def _evaluate_string(connection: CdpConnection, expression: str) -> str | None:
    result = await connection.send("Runtime.evaluate", {"expression": expression, "returnByValue": True})
    if not result or result.get("exceptionDetails"):
        return None
    value = (result.get("result") or {}).get("value")
    return str(value) if value is not None else None


def _is_expired_or_expiring(token: str, skew_seconds: int = 60) -> bool:
    try:
        import base64
        import time

        parts = token.split(".")
        if len(parts) < 2:
            return True
        payload = parts[1] + "=" * (-len(parts[1]) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
        exp = int(data.get("exp", 0))
        return exp <= int(time.time()) + skew_seconds
    except Exception:
        return True
