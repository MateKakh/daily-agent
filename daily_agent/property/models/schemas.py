"""Pydantic models: input validation and normalized output shapes."""

from typing import Literal

from pydantic import BaseModel, field_validator

GEORGIAN_LETTERS = r"\u10a0-\u10ff"
# Georgian Mkhedruli letters, Latin letters, hyphen, apostrophe, single spaces.
_NAME_PATTERN = rf"^[A-Za-z{GEORGIAN_LETTERS}][A-Za-z{GEORGIAN_LETTERS}'\- ]*$"
_CADCODE_PATTERN = r"^\d{2,3}[.\-]\d{1,2}[.\-]\d{1,2}[.\-]\d{3}$"


class NameValidationError(ValueError):
    pass


class SearchRequest(BaseModel):
    """A search by name. First name is optional — surname-only searches work.

    (Surname-only matches anyone with that surname; the UI/API surface this
    ambiguity in the result disclaimers.)
    """

    first_name: str = ""
    last_name: str
    page: int = 1

    @field_validator("first_name", "last_name")
    @classmethod
    def _validate_name(cls, v: str, info) -> str:
        v = " ".join(v.split())  # collapse internal whitespace
        if not v:
            if info.field_name == "first_name":
                return v  # first name is optional
            raise NameValidationError("last_name is required")
        if not (2 <= len(v) <= 64):
            raise NameValidationError(f"{info.field_name} must be 2-64 characters")
        import re

        if not re.fullmatch(_NAME_PATTERN, v):
            raise NameValidationError(
                f"{info.field_name}: only Georgian or Latin letters, "
                "hyphens and apostrophes are allowed"
            )
        return v

    @field_validator("page")
    @classmethod
    def _validate_page(cls, v: int) -> int:
        if v < 1:
            raise ValueError("page must be >= 1")
        return v


class OwnerInfo(BaseModel):
    id_number: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    person_name: str | None = None
    person_type: str | None = None
    org_name: str | None = None
    org_tax_id: str | None = None


class CadastralInfo(BaseModel):
    cadastral_code: str
    address: str | None = None
    owners: list[OwnerInfo] = []
    links: dict[str, str] = {}
    source: str = "my.gov.ge (NaprHelper/GetAddressByCadCode)"


class ApplicationItem(BaseModel):
    app_id: str
    reg_number: str
    reg_date: str | None = None
    last_action_date: str | None = None
    status: str | None = None
    status_color: str | None = None
    transaction: str | None = None
    applicants: list[str] = []
    address: str | None = None
    links: dict[str, str] = {}


class SearchPage(BaseModel):
    first_name: str
    last_name: str
    page: int
    last_page: int
    total: int
    items: list[ApplicationItem]
    disclaimers: list[str] = [
        "Results are real-estate registry registration applications, not a certified "
        "or complete list of properties currently owned by the person.",
        "Names are matched as free text; different people may share a name.",
        "For legally binding information order the official extract "
        "(napr.gov.ge / my.gov.ge / Public Service Hall).",
    ]


class HistoryEntry(BaseModel):
    id: int
    first_name: str
    last_name: str
    created_at: str
    total: int
    pages_seen: int


def normalize_cadastral_code(code: str) -> str:
    code = code.strip()
    import re

    if not re.fullmatch(_CADCODE_PATTERN, code):
        raise ValueError(
            "cadastral code must look like NN.NN.NN.NNN (dots or dashes), "
            "e.g. 69.04.71.558"
        )
    return code
