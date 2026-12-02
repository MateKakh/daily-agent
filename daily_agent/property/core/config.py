"""Settings for the property search: plain literals, this project keeps its
configuration in the code, not in a settings framework. Values match the
official portals' polite-use defaults."""
from ... import config as agent_config


class Settings:
    # official service endpoints (change only if the portals change)
    napr_search_url = "https://naprweb.reestri.gov.ge/api/search"
    mygov_cadcode_url = "https://api.my.gov.ge/api/NaprHelper/GetAddressByCadCode"

    request_timeout_s = 15.0
    rate_limit_rps = 1.0     # polite: at most one request per second
    max_retries = 3
    breaker_failure_threshold = 5
    breaker_cooldown_s = 60.0

    user_agent = "GeorgianPropertyNameSearch/0.1 (daily-agent)"

    save_search_history = False  # opt-in: would store who YOU searched for
    db_path = str(agent_config.DATA_DIR / "property_history.db")
    max_aggregate_pages = 5


_settings = None


def get_settings():
    """Cached settings accessor (module-level singleton, reload-safe)."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_settings_cache():
    """Used by tests to force a fresh Settings."""
    global _settings
    _settings = None
