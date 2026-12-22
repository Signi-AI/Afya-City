import math
from typing import Annotated, Generic, Literal, TypeVar

from fastapi import Query
from pydantic import BaseModel, ConfigDict

T = TypeVar("T")
MAX_PAGE_LIMIT = 100


class PaginationParams:
    def __init__(
        self,
        page: Annotated[int, Query(ge=1)] = 1,
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = 20,
        search: Annotated[str | None, Query()] = None,
        sort_by: Annotated[str, Query()] = "created_at",
        order: Annotated[Literal["asc", "desc"], Query()] = "desc",
    ) -> None:
        if page < 1:
            raise ValueError("page must be >= 1")
        if limit < 1 or limit > MAX_PAGE_LIMIT:
            raise ValueError(f"limit must be between 1 and {MAX_PAGE_LIMIT}")
        normalized_order = order.lower()
        if normalized_order not in {"asc", "desc"}:
            raise ValueError("order must be 'asc' or 'desc'")
        self.page = page
        self.limit = limit
        self.search = search.strip() if search and search.strip() else None
        self.sort_by = sort_by
        self.order = normalized_order
        self.offset = (page - 1) * limit


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total: int
    total_pages: int
    page: int
    limit: int
    counts: dict[str, int] | None = None

    model_config = ConfigDict(from_attributes=True)


def compute_total_pages(total: int, limit: int) -> int:
    if limit <= 0 or total <= 0:
        return 1
    return math.ceil(total / limit)
