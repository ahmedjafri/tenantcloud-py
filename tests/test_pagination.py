from tenantcloud.models import TransactionCategory, TransactionStatus
from tenantcloud.pagination import Page, PaginatedSource, TransactionSource, UnitSource


async def test_get_all_stops_at_total_and_respects_max_results() -> None:
    calls: list[int] = []

    async def get_page(page_no: int, extra_query: str) -> Page[int]:
        calls.append(page_no)
        start = (page_no - 1) * 2
        return Page(entries=[start + 1, start + 2], page_no=page_no, total_entries=5)

    source = PaginatedSource(get_page)

    assert await source.get_all(max_results=3) == [1, 2, 3]
    assert calls == [1, 2]


def test_transaction_filters_are_chained_immutably() -> None:
    async def get_page(page_no: int, extra_query: str) -> Page[int]:
        return Page([], page_no, 0)

    source = (
        TransactionSource(get_page)
        .for_category(TransactionCategory.INCOME)
        .for_status(TransactionStatus.WITH_BALANCE)
        .sort_by_date_descending()
    )

    assert source.extra_query == "&filter[category][]=income&filter[status]=with_balance&sort=-date,-id"


def test_unit_occupied_alias_preserves_upstream_typo() -> None:
    async def get_page(page_no: int, extra_query: str) -> Page[int]:
        return Page([], page_no, 0)

    assert UnitSource(get_page).only_occuped().extra_query == "&filter[is_rented]=true"
