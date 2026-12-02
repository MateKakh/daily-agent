"""Errors surfaced to the API layer."""


class UpstreamServiceError(Exception):
    """The official service is unavailable or returned an unexpected response."""

    def __init__(self, service: str, detail: str) -> None:
        super().__init__(f"{service}: {detail}")
        self.service = service
        self.detail = detail


class UpstreamChangedError(UpstreamServiceError):
    """The official service responded in an unexpected shape (endpoint may have changed)."""
