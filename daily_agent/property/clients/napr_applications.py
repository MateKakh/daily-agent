"""Client for the official NAPR real-estate registry application search.

Endpoint (verified 2026-12-01, anonymous, undocumented internal API of the
official portal at https://naprweb.reestri.gov.ge/_dea/#/search):

    POST {base}/api/search
    {"regno": "", "datefrom": "", "dateto": "", "person": "<text>",
     "address": "", "cadcode": "", "page": 1}

The endpoint returns list-level application data only. Application *details*
are reCAPTCHA-protected in the official UI and are deliberately NOT fetched.
"""

import httpx

from ..core.config import Settings
from ..core.errors import UpstreamChangedError, UpstreamServiceError
from ..core.http import ResilientHttpClient
from ..core.logging import get_logger
from ..core.ratelimit import CircuitBreaker, RateLimiter
from ..models.schemas import ApplicationItem

logger = get_logger(__name__)

OFFICIAL_SEARCH_PAGE = "https://naprweb.reestri.gov.ge/_dea/#/search"
EXTRACT_ORDER_PAGE = "https://www.my.gov.ge/ka-ge/services/5/service/176"
MAPS_PAGE = "https://maps.gov.ge/map/portal"


def application_detail_url(app_id: str) -> str:
    """Deep link to the application detail view in the official portal.

    The official SPA itself navigates to `#/view/{appID}` (verified in
    naprweb.min.js: `i.view=function(t){e.path("/view/"+t)}`). The detail page
    is where additional information and the downloadable documents/PDFs
    (served from /api/letter/...) appear, after the portal's own reCAPTCHA.
    """
    return f"https://naprweb.reestri.gov.ge/_dea/#/view/{app_id}"


def application_search_url(reg_number: str) -> str:
    """Deep link that pre-fills the official search with a registration number."""
    return f"https://naprweb.reestri.gov.ge/_dea/#/search/{reg_number}"


class NaprApplicationSearchClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self.settings = settings
        self.http = ResilientHttpClient(
            service_name="napr-application-search",
            rate_limiter=RateLimiter(settings.rate_limit_rps),
            breaker=CircuitBreaker(
                settings.breaker_failure_threshold, settings.breaker_cooldown_s
            ),
            timeout_s=settings.request_timeout_s,
            user_agent=settings.user_agent,
            max_retries=settings.max_retries,
            transport=transport,
        )

    def close(self) -> None:
        self.http.close()

    def search_person(self, person: str, page: int = 1) -> dict:
        """Search applications by person free text (name / personal number / org).

        Returns the raw payload dict: {applist: [...], page, lastpage, total}.
        """
        payload = {
            "regno": "",
            "datefrom": "",
            "dateto": "",
            "person": person,
            "address": "",
            "cadcode": "",
            "page": page,
        }
        response = self.http.request(
            "POST", self.settings.napr_search_url, json=payload
        )
        if response.status_code != 200:
            raise UpstreamServiceError(
                "napr-application-search",
                f"unexpected status {response.status_code}",
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise UpstreamChangedError(
                "napr-application-search", f"non-JSON response: {response.text[:200]!r}"
            ) from exc
        if not isinstance(body, dict) or "applist" not in body:
            raise UpstreamChangedError(
                "napr-application-search",
                f"unexpected response shape: {str(body)[:200]!r}",
            )
        return body

    @staticmethod
    def to_items(body: dict) -> tuple[list[ApplicationItem], int, int, int]:
        """Normalize the raw payload into (items, page, last_page, total).

        Tolerant to missing keys: the upstream API is undocumented and may drift.
        """
        items: list[ApplicationItem] = []
        for entry in body.get("applist") or []:
            if not isinstance(entry, dict):
                continue
            reg_number = str(entry.get("regNumber") or entry.get("regno") or "")
            app_id = str(entry.get("appID") or "")
            if not reg_number and not app_id:
                continue  # unusable record
            applicants_raw = entry.get("applicants") or []
            if isinstance(applicants_raw, str):
                applicants_raw = [applicants_raw]
            links: dict[str, str] = {
                "official_search_page": OFFICIAL_SEARCH_PAGE,
                "order_official_extract": EXTRACT_ORDER_PAGE,
            }
            if app_id:
                # Official detail page: additional info + downloadable documents/PDFs
                links["application_details"] = application_detail_url(app_id)
            if reg_number:
                links["application_by_reg_number"] = application_search_url(reg_number)
            items.append(
                ApplicationItem(
                    app_id=app_id,
                    reg_number=reg_number,
                    reg_date=_s(entry.get("appRegDate")),
                    last_action_date=_s(entry.get("lastActDate")),
                    status=_s(entry.get("status")),
                    status_color=_s(entry.get("statcolor")),
                    transaction=_s(entry.get("webTransact")),
                    applicants=[_s(a) for a in applicants_raw if _s(a)],
                    address=_s(entry.get("address")),
                    links=links,
                )
            )
        page = _i(body.get("page"), 1)
        last_page = max(_i(body.get("lastpage"), 0), 0)
        total = _i(body.get("total"), len(items))
        return items, page, last_page, total


def _s(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _i(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
