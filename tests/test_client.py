import httpx
import pytest

from tenantcloud import StaticTokenProvider, TenantCloudClient, TenantCloudClientError


@pytest.mark.asyncio
async def test_client_adds_bearer_and_parses_json_api_page() -> None:
    seen_auth: list[str | None] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("authorization"))
        assert str(request.url).endswith("/contacts?page=1&filter[roles][]=tenant")
        return httpx.Response(
            200,
            json={
                "data": [{"id": "123", "attributes": {"name": "Tenant", "email": "tenant@example.com"}}],
                "meta": {"pagination": {"total": 1}},
            },
        )

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://api.tenantcloud.com/")
    client = TenantCloudClient(StaticTokenProvider("abc"), http_client=http)

    contacts = await client.contacts.only_tenants().get_all()

    assert seen_auth == ["Bearer abc"]
    assert contacts[0].id == 123
    assert contacts[0].name == "Tenant"
    await http.aclose()


@pytest.mark.asyncio
async def test_client_retries_once_after_unauthorized() -> None:
    class RotatingProvider:
        def __init__(self) -> None:
            self.rejected: list[str] = []
            self.calls = 0

        async def get_token(self) -> str | None:
            self.calls += 1
            return "old" if self.calls == 1 else "new"

        async def on_token_rejected(self, rejected_token: str) -> None:
            self.rejected.append(rejected_token)

    statuses = [401, 200]
    auth_headers: list[str | None] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        auth_headers.append(request.headers.get("authorization"))
        status = statuses.pop(0)
        return httpx.Response(status, json={"user": {"id": 7, "firstName": "A", "lastName": "B"}})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://api.tenantcloud.com/")
    provider = RotatingProvider()
    client = TenantCloudClient(provider, http_client=http)

    user = await client.get_user_info()

    assert user is not None
    assert user.id == 7
    assert provider.rejected == ["old"]
    assert auth_headers == ["Bearer old", "Bearer new"]
    await http.aclose()


@pytest.mark.asyncio
async def test_static_provider_invalidates_rejected_token() -> None:
    provider = StaticTokenProvider("token")

    await provider.on_token_rejected("token")

    assert await provider.get_token() is None


@pytest.mark.asyncio
async def test_client_raises_when_no_token() -> None:
    client = TenantCloudClient(StaticTokenProvider(""))

    with pytest.raises(TenantCloudClientError) as exc:
        await client.get_user_info()

    assert exc.value.status_code == 401
    await client.aclose()
