"""Polite HTTP GET with retries. Returns None on 404 (file does not exist), raises FetchError otherwise."""
from __future__ import annotations
import random, time, urllib.error, urllib.request

UA = "amate-research/0.1 (personal research use)"


class FetchError(Exception):
    pass


def get(url: str, retries: int = 4, timeout: int = 30, sleep=time.sleep) -> bytes | None:
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            last = e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
        if attempt < retries:
            sleep(min(60, 2 ** attempt + random.random()))
    raise FetchError(f"{url}: {last}")
