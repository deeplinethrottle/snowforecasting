"""Shared HTTP session with retries and a polite User-Agent."""

from __future__ import annotations

import os

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

DEFAULT_UA = "DeepLineThrottle-SnowCollector/0.1 (+https://github.com/deeplinethrottle/snowforecasting)"
TIMEOUT = 45

_session: requests.Session | None = None


def session() -> requests.Session:
    global _session
    if _session is None:
        s = requests.Session()
        retry = Retry(
            total=4,
            backoff_factor=2,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
        )
        s.mount("https://", HTTPAdapter(max_retries=retry))
        s.headers["User-Agent"] = os.environ.get("SNOW_USER_AGENT", DEFAULT_UA)
        _session = s
    return _session


def get_json(url: str, params: dict | None = None, headers: dict | None = None) -> dict:
    r = session().get(url, params=params, headers=headers, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def get_text(url: str, params: dict | None = None) -> str:
    r = session().get(url, params=params, timeout=TIMEOUT)
    r.raise_for_status()
    return r.text
