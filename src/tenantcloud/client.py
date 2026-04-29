from __future__ import annotations

from typing import Any, Callable, TypeVar

import httpx

from .auth import TokenProvider
from .exceptions import TenantCloudClientError
from .models import Contact, Lease, Property, Transaction, Unit, UserInfo
from .pagination import ContactSource, LeaseSource, Page, PaginatedSource, TransactionSource, UnitSource

T = TypeVar("T")


class TenantCloudClient:
    def __init__(
        self,
        token_provider: TokenProvider,
        *,
        base_url: str = "https://api.tenantcloud.com/",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._token_provider = token_provider
        self._owns_http_client = http_client is None
        self._http = http_client or httpx.AsyncClient(
            base_url=base_url,
            headers={
                "User-Agent": "tenantcloud-py/0.1",
                "Accept": "application/json, text/json, text/plain, text/*",
            },
            follow_redirects=True,
        )
        self.contacts: ContactSource[Contact] = ContactSource(
            lambda page, query: self._get_json_api_page("contacts", Contact.from_api, page, query)
        )
        self.properties: PaginatedSource[Property] = PaginatedSource(
            lambda page, query: self._get_json_api_page("properties", Property.from_api, page, query)
        )
        self.units: UnitSource[Unit] = UnitSource(
            lambda page, query: self._get_json_api_page("units", Unit.from_api, page, query)
        )
        self.transactions: TransactionSource[Transaction] = TransactionSource(
            lambda page, query: self._get_json_api_page("transactions", Transaction.from_api, page, query)
        )
        self.leases: LeaseSource[Lease] = LeaseSource(
            lambda page, query: self._get_json_api_page("leases", Lease.from_api, page, query)
        )

    async def __aenter__(self) -> "TenantCloudClient":
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_http_client:
            await self._http.aclose()

    async def get_user_info(self) -> UserInfo | None:
        data = await self._get_json("auth/user")
        user = data.get("user")
        return UserInfo.from_api(user) if isinstance(user, dict) else None

    async def _get_json_api_page(
        self,
        endpoint: str,
        factory: Callable[[dict[str, Any]], T],
        page_no: int,
        extra_query: str,
    ) -> Page[T]:
        data = await self._get_json(f"{endpoint}?page={page_no}{extra_query}")
        entries = []
        for item in data.get("data") or []:
            attributes = item.get("attributes") or {}
            if "id" in item:
                attributes = {**attributes, "id": item["id"]}
            entries.append(factory(attributes))
        total = ((data.get("meta") or {}).get("pagination") or {}).get("total") or 0
        return Page(entries=entries, page_no=page_no, total_entries=int(total))

    async def _get_json(self, uri: str) -> dict[str, Any]:
        response = await self._send("GET", uri)
        if 200 <= response.status_code < 300:
            payload = response.json()
            if not isinstance(payload, dict):
                raise TenantCloudClientError(response.status_code, "Unexpected response payload")
            return payload
        try:
            error = response.json()
            message = error.get("message") or "HTTP error"
        except Exception:
            message = response.text or "HTTP error"
        raise TenantCloudClientError(response.status_code, message)

    async def _send(self, method: str, uri: str) -> httpx.Response:
        token = await self._token_provider.get_token()
        if not token:
            raise TenantCloudClientError(401, "No auth token available")
        response = await self._http.request(method, uri, headers={"Authorization": f"Bearer {token}"})
        if response.status_code != 401:
            return response

        await response.aclose()
        await self._token_provider.on_token_rejected(token)
        new_token = await self._token_provider.get_token()
        if not new_token or new_token == token:
            raise TenantCloudClientError(401, "Auth token rejected and no new token available")
        return await self._http.request(method, uri, headers={"Authorization": f"Bearer {new_token}"})
