import base64
import json
import time

import httpx
import pytest

from tenantcloud.auth import CdpTokenProvider, FileTokenStore, TokenSet


def _jwt(exp: int) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    return f"header.{payload}.sig"


@pytest.mark.asyncio
async def test_file_token_store_round_trips(tmp_path) -> None:
    store = FileTokenStore(tmp_path / "tokens.json")
    tokens = TokenSet("access", "refresh", "fingerprint")

    await store.save(tokens)

    assert await store.load() == tokens
    await store.delete()
    assert await store.load() is None


@pytest.mark.asyncio
async def test_cdp_provider_refreshes_expired_stored_token(monkeypatch, tmp_path) -> None:
    store = FileTokenStore(tmp_path / "tokens.json")
    old = TokenSet(_jwt(int(time.time()) - 60), "refresh-old", "fingerprint")
    await store.save(old)

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/auth/token"
        assert request.headers["authorization"] == f"Bearer {old.access_token}"
        assert request.headers["x-requested-with"] == "XMLHttpRequest"
        body = json.loads(request.content)
        assert body["refresh_token"] == "refresh-old"
        assert body["fingerprint"] == "fingerprint"
        return httpx.Response(200, json={"access_token": _jwt(int(time.time()) + 3600), "refresh_token": "refresh-new"})

    original_client = httpx.AsyncClient

    def client_factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return original_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client_factory)
    provider = CdpTokenProvider(token_store=store)

    token = await provider.get_token()
    saved = await store.load()

    assert token is not None
    assert saved is not None
    assert saved.refresh_token == "refresh-new"
