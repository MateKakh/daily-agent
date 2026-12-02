"""Search orchestration: validation, query building, pagination, dedupe, history."""

from ..clients.mygov_cadcode import MyGovCadastralClient
from ..clients.napr_applications import NaprApplicationSearchClient
from ..core.config import Settings, get_settings
from ..core.logging import get_logger
from ..db.history import SearchHistory
from ..models.schemas import (
    ApplicationItem,
    CadastralInfo,
    SearchPage,
    SearchRequest,
    normalize_cadastral_code,
)

logger = get_logger(__name__)


class SearchService:
    def __init__(
        self,
        settings: Settings | None = None,
        napr_client: NaprApplicationSearchClient | None = None,
        cadcode_client: MyGovCadastralClient | None = None,
        history: SearchHistory | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.napr = napr_client or NaprApplicationSearchClient(self.settings)
        self.cadcode = cadcode_client or MyGovCadastralClient(self.settings)
        self.history = history or SearchHistory(self.settings)

    # --- name search -------------------------------------------------------

    def search_by_name(self, request: SearchRequest, aggregate: bool = False) -> SearchPage:
        """Query the official application search by first+last name.

        aggregate=False: return the requested upstream page only.
        aggregate=True:  fetch pages up to settings.max_aggregate_pages and
                         merge + deduplicate (by reg number / app id).
        """
        person = f"{request.first_name} {request.last_name}".strip()
        seen: dict[tuple[str, str], ApplicationItem] = {}
        items: list[ApplicationItem] = []
        page_no, last_page, total = request.page, 0, 0
        pages_seen = 0

        max_pages = self.settings.max_aggregate_pages if aggregate else 1
        for offset in range(max_pages):
            page_no = request.page + offset
            body = self.napr.search_person(person, page=page_no)
            page_items, page_no, last_page, total = NaprApplicationSearchClient.to_items(body)
            pages_seen += 1
            for item in page_items:
                key = (item.reg_number or f"appid:{item.app_id}", item.app_id)
                if key in seen:
                    logger.info(
                        "duplicate application skipped",
                        extra={"event_data": {"reg_number": item.reg_number}},
                    )
                    continue
                seen[key] = item
                items.append(item)
            if not page_items or (last_page and page_no >= last_page):
                break

        result = SearchPage(
            first_name=request.first_name,
            last_name=request.last_name,
            page=request.page,
            last_page=last_page,
            total=total,
            items=items,
        )
        self.history.record(
            request.first_name, request.last_name, total=total, pages_seen=pages_seen
        )
        logger.info(
            "search completed",
            extra={
                "event_data": {
                    "pages_seen": pages_seen,
                    "returned": len(items),
                    "upstream_total": total,
                }
            },
        )
        return result

    # --- cadastral enrichment ----------------------------------------------

    def lookup_cadastral(self, cadastral_code: str) -> CadastralInfo:
        code = normalize_cadastral_code(cadastral_code)
        return self.cadcode.lookup(code)

    def close(self) -> None:
        self.napr.close()
        self.cadcode.close()
        self.history.close()
