"""Public notices, independent from authenticated IBO requests."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
import re
import unicodedata

import requests
from bs4 import BeautifulSoup

NOTICES_URL = "https://www.wodnik.net.pl/awarie"


class NoticeError(ValueError):
    """Public notice source could not be verified."""


@dataclass(frozen=True, slots=True)
class Notice:
    kind: str
    title: str
    published_date: date | None

    @property
    def key(self):
        return sha256(f"{self.kind}:{self.title}".encode()).hexdigest()


def normalize(text):
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def parse_notices(html):
    """Read published headings, never infer whether the incident is active."""
    soup = BeautifulSoup(html, "html.parser")
    headings = soup.find_all(re.compile(r"^h[1-6]$"))
    section = None
    recognized = set()
    result = []
    seen = set()
    for element in headings:
        title = element.get_text(" ", strip=True)
        normalized = normalize(title)
        level = int(element.name[1])
        if level == 3 and normalized in ("prace planowane", "awarie"):
            section = "planned" if normalized == "prace planowane" else "failure"
            recognized.add(section)
            continue
        if level <= 3:
            section = None
            continue
        if level != 4 or section is None or not title:
            continue
        if len(title) > 500:
            raise NoticeError("Niepoprawny tytul komunikatu")
        match = re.search(r"(?<!\d)(\d{1,2}\.\d{1,2}\.\d{4})(?!\d)", title)
        day = None
        if match:
            try:
                day = datetime.strptime(match.group(1), "%d.%m.%Y").date()
            except ValueError:
                raise NoticeError("Niepoprawna data komunikatu") from None
        notice = Notice(section, title, day)
        if notice.key not in seen:
            seen.add(notice.key)
            result.append(notice)
    if recognized != {"planned", "failure"}:
        raise NoticeError("Nie rozpoznano sekcji komunikatow")
    if len(result) > 200:
        raise NoticeError("Przekroczono limit komunikatow")
    return tuple(result)


def fetch_notices():
    """Fixed HTTPS GET, isolated session, no cookies from IBO or redirects."""
    try:
        with requests.Session() as session:
            session.trust_env = False
            with session.get(NOTICES_URL, timeout=(10, 30), verify=True,
                             allow_redirects=False, stream=True) as response:
                if response.status_code != 200:
                    raise NoticeError("Nie udalo sie pobrac komunikatow")
                data = bytearray()
                for chunk in response.iter_content(chunk_size=65536):
                    data.extend(chunk)
                    if len(data) > 2_000_000:
                        raise NoticeError("Przekroczono limit odpowiedzi")
                return parse_notices(bytes(data))
    except requests.RequestException:
        raise NoticeError("Blad polaczenia ze strona komunikatow") from None


def matching_notices(notices, terms):
    """Literal whole-term match in titles only; not a property-level guarantee."""
    if not terms:
        return ()
    normalized = [normalize(term) for term in terms if isinstance(term, str) and normalize(term)]
    return tuple(notice for notice in notices if any(
        re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", normalize(notice.title))
        for term in normalized
    ))
