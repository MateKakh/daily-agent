"""Client for the my.gov.ge cadastral-code helper (address + current owners).

Endpoint (verified 2026-12-01, anonymous, undocumented internal API of the
official extract-ordering form):

    GET https://api.my.gov.ge/api/NaprHelper/GetAddressByCadCode?cadCode=<code>
    {"address": ..., "owners": [{"idNumber", "firstName", "lastName",
     "personName", "personType", "orgName", "orgTaxId"}] | null}
"""

import httpx

from ..core.config import Settings
from ..core.errors import UpstreamChangedError, UpstreamServiceError
from ..core.http import ResilientHttpClient
from ..core.logging import get_logger
from ..core.ratelimit import CircuitBreaker, RateLimiter
from ..models.schemas import CadastralInfo, OwnerInfo, normalize_cadastral_code

logger = get_logger(__name__)


class MyGovCadastralClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self.settings = settings
        self.http = ResilientHttpClient(
            service_name="mygov-cadcode",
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

    def lookup(self, cadastral_code: str) -> CadastralInfo:
        code = normalize_cadastral_code(cadastral_code)
        response = self.http.request(
            "GET",
            self.settings.mygov_cadcode_url,
            params={"cadCode": code},
        )
        if response.status_code != 200:
            raise UpstreamServiceError(
                "mygov-cadcode", f"unexpected status {response.status_code}"
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise UpstreamChangedError(
                "mygov-cadcode", f"non-JSON response: {response.text[:200]!r}"
            ) from exc
        if not isinstance(body, dict) or "address" not in body or "owners" not in body:
            raise UpstreamChangedError(
                "mygov-cadcode", f"unexpected response shape: {str(body)[:200]!r}"
            )
        owners_raw = body.get("owners") or []
        if isinstance(owners_raw, dict):
            owners_raw = [owners_raw]
        owners = [
            OwnerInfo(
                id_number=o.get("idNumber"),
                first_name=o.get("firstName"),
                last_name=o.get("lastName"),
                person_name=o.get("personName"),
                person_type=o.get("personType"),
                org_name=o.get("orgName"),
                org_tax_id=o.get("orgTaxId"),
            )
            for o in owners_raw
            if isinstance(o, dict)
        ]
        links = {
            "order_official_extract": (
                "https://www.my.gov.ge/ka-ge/services/5/service/176"
            ),
            "cadastral_map": "https://maps.gov.ge/map/portal",
            "official_search_page": "https://naprweb.reestri.gov.ge/_dea/#/search",
        }
        return CadastralInfo(
            cadastral_code=code,
            address=body.get("address"),
            owners=owners,
            links=links,
        )
