from __future__ import annotations

from dataclasses import dataclass
from typing import Awaitable, Callable, Generic, TypeVar

from .models import TransactionCategory, TransactionStatus

T = TypeVar("T")
PageGetter = Callable[[int, str], Awaitable["Page[T]"]]


@dataclass(frozen=True, slots=True)
class Page(Generic[T]):
    entries: list[T]
    page_no: int
    total_entries: int


class PaginatedSource(Generic[T]):
    def __init__(self, page_getter: PageGetter[T], extra_query: str = "") -> None:
        self._page_getter = page_getter
        self._extra_query = extra_query

    @property
    def extra_query(self) -> str:
        return self._extra_query

    async def get_page(self, page_no: int = 1) -> Page[T]:
        return await self._page_getter(page_no, self._extra_query)

    async def get_all(self, max_results: int = 300) -> list[T]:
        page_no = 1
        results: list[T] = []
        while len(results) < max_results:
            page = await self.get_page(page_no)
            remaining = max_results - len(results)
            results.extend(page.entries[:remaining])
            if len(results) >= page.total_entries or not page.entries:
                break
            page_no += 1
        return results

    def _with_query(self, query: str) -> "PaginatedSource[T]":
        return self.__class__(self._page_getter, self._extra_query + query)


class ContactSource(PaginatedSource[T]):
    def only_tenants(self) -> "ContactSource[T]":
        return self._with_query("&filter[roles][]=tenant")

    def only_moved_in(self) -> "ContactSource[T]":
        return self._with_query("&filter[tenant_contact_type]=moved_in")

    def only_professionals(self) -> "ContactSource[T]":
        return self._with_query("&filter[roles][]=professional")

    def only_archived(self) -> "ContactSource[T]":
        return self._with_query("&filter[status]=archived")


class LeaseSource(PaginatedSource[T]):
    def only_active(self) -> "LeaseSource[T]":
        return self._with_query("&filter[lease_status][]=active")

    def for_property(self, property_id: int) -> "LeaseSource[T]":
        return self._with_query(f"&filter[property_id][]={property_id}")

    def for_unit(self, unit_id: int) -> "LeaseSource[T]":
        return self._with_query(f"&filter[unit_id]={unit_id}")


class UnitSource(PaginatedSource[T]):
    def only_occupied(self) -> "UnitSource[T]":
        return self._with_query("&filter[is_rented]=true")

    def only_occuped(self) -> "UnitSource[T]":
        return self.only_occupied()

    def only_vacant(self) -> "UnitSource[T]":
        return self._with_query("&filter[is_rented]=false")

    def for_property(self, property_id: int) -> "UnitSource[T]":
        return self._with_query(f"&filter[property_id][]={property_id}")


class TransactionSource(PaginatedSource[T]):
    def for_tenant(self, tenant_id: int) -> "TransactionSource[T]":
        return self._with_query(f"&filter[client_id]={tenant_id}")

    def for_property(self, property_id: int) -> "TransactionSource[T]":
        return self._with_query(f"&filter[property_id][]={property_id}")

    def for_unit(self, unit_id: int) -> "TransactionSource[T]":
        return self._with_query(f"&filter[unit_id]={unit_id}")

    def for_status(self, status: TransactionStatus) -> "TransactionSource[T]":
        return self._with_query(f"&filter[status]={status.to_query_value()}")

    def for_category(self, category: TransactionCategory) -> "TransactionSource[T]":
        return self._with_query(f"&filter[category][]={category.value}")

    def sort_by_date_descending(self) -> "TransactionSource[T]":
        return self._with_query("&sort=-date,-id")
