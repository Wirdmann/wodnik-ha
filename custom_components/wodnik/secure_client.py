"""Restricted HTTP transport for the WODNIK IBO portal."""
from __future__ import annotations

from urllib.parse import urlsplit, parse_qs

import requests

HOST = "ibo.wodnik.net.pl"
BASE = "https://" + HOST + "/client/"
GET_PATHS = frozenset({
    "/client/Login.aspx", "/client/Default.aspx",
    "/client/Faktury.aspx", "/client/NiezaplaconePlatnosci.aspx",
    "/client/WszystkiePlatnosci.aspx", "/client/Posesje.aspx",
    "/client/Uslugi.aspx", "/client/HistoriaOdczytu.aspx",
    "/client/KosztyFormula.aspx", "/client/Analizy.aspx",
    "/client/wykresy/DaneKosztyFormula.aspx",
    "/client/wykresy/DaneAnalizy.aspx",
})
POST_PATHS = frozenset({
    "/client/Login.aspx", "/client/Faktury.aspx",
    "/client/WszystkiePlatnosci.aspx", "/client/Posesje.aspx",
    "/client/HistoriaOdczytu.aspx", "/client/Analizy.aspx",
})


class SecurityError(requests.RequestException):
    """A request violated the transport policy."""


def checked_url(method: str, url: str) -> str:
    """Reject other origins, unrecognized routes and unexpected query fields."""
    try:
        parts = urlsplit(url)
        if (parts.scheme != "https" or parts.hostname != HOST
                or parts.username is not None or parts.password is not None
                or parts.port not in (None, 443) or parts.fragment):
            raise ValueError
        allowed = GET_PATHS if method == "GET" else POST_PATHS if method == "POST" else ()
        if parts.path not in allowed:
            raise ValueError
        query = parse_qs(parts.query, keep_blank_values=True, strict_parsing=True)
        if parts.path in {
            "/client/Uslugi.aspx", "/client/HistoriaOdczytu.aspx",
            "/client/KosztyFormula.aspx", "/client/wykresy/DaneKosztyFormula.aspx",
        }:
            if query and (set(query) != {"id"} or len(query["id"]) != 1
                          or not query["id"][0].isascii() or not query["id"][0].isdigit()):
                raise ValueError
        elif parts.path == "/client/Login.aspx" and method == "GET":
            if query and (set(query) != {"ReturnUrl"} or len(query["ReturnUrl"]) != 1):
                raise ValueError
        elif query:
            raise ValueError
        return parts.path
    except (TypeError, ValueError):
        raise SecurityError("Niedozwolony adres lub metoda IBO") from None

    
def checked_post(path, body):
    """Only known read forms and navigation callbacks may be submitted."""
    try:
        if isinstance(body, bytes):
            body = body.decode("ascii")
        if not isinstance(body, str) or len(body) > 2_000_000:
            raise ValueError
        fields = parse_qs(body, keep_blank_values=True, max_num_fields=1000)
        def one(name):
            values = fields.get(name, [""])
            if len(values) != 1:
                raise ValueError
            return values[0]
        if path == "/client/Login.aspx":
            valid = (bool(one("tbUserName")) and bool(one("tbPassword"))
                     and one("btLogin") == "Zaloguj"
                     and not one("__CALLBACKID") and not one("__EVENTTARGET"))
        elif path == "/client/Posesje.aspx":
            valid = (one("__EVENTTARGET") == "ctl00$ContentPlaceHolder1$XListaObiekt"
                     and not one("__CALLBACKID"))
        elif path == "/client/Analizy.aspx":
            valid = (one("ctl00$ContentPlaceHolder1$ctl00$xOdswiez") == "Odśwież"
                     and not one("__EVENTTARGET") and not one("__CALLBACKID"))
        else:
            controls = {
                "/client/Faktury.aspx": "ctl00$ContentPlaceHolder1$BootstrapGridView1",
                "/client/WszystkiePlatnosci.aspx": "ctl00$ContentPlaceHolder1$ctl00$PC_0$gvNadplaty",
                "/client/HistoriaOdczytu.aspx": "ctl00$ContentPlaceHolder1$GridView",
            }
            import re
            valid = (one("__CALLBACKID") == controls.get(path)
                     and not one("__EVENTTARGET")
                     and re.fullmatch(r"c\\d+:KV\\|\\d+;.*;CT\\|2;\\{\\};GB\\|\\d+;12\\|PAGERONCLICK\\d+\\|PN\\d+;", one("__CALLBACKPARAM")) is not None)
        if not valid:
            raise ValueError
    except (ValueError, UnicodeError, TypeError):
        raise SecurityError("Niedozwolona operacja formularza IBO") from None


class ReadOnlySession(requests.Session):
    """Validate every prepared request and every redirect before dispatch."""

    def __init__(self):
        super().__init__()
        self.trust_env = False
        self.verify = True
        self.max_redirects = 5
        self.headers.update({
            "User-Agent": "Mozilla/5.0",
            "Accept-Language": "pl-PL,pl;q=0.9",
        })

    def send(self, request, **kwargs):
        follow = kwargs.pop("allow_redirects", True)
        if kwargs.get("verify", True) is not True or kwargs.get("proxies"):
            raise SecurityError("Niedozwolone ustawienia TLS lub proxy")
        kwargs.update(verify=True, proxies={}, allow_redirects=False)
        history = []
        for hop in range(self.max_redirects + 1):
            path = checked_url(request.method, request.url)
            if request.method == "POST":
                checked_post(path, request.body)
            if hop and request.method != "GET":
                raise SecurityError("Zablokowano przekierowanie ponawiające POST")
            response = super().send(request, **kwargs)
            if not follow or not response.is_redirect:
                response.history = history
                return response
            next_request = response.next
            if next_request is None or hop == self.max_redirects:
                response.close()
                raise SecurityError("Nieprawidłowe przekierowanie IBO")
            history.append(response)
            response.close()
            request = next_request
        raise SecurityError("Przekroczono limit przekierowań")

    def close(self):
        self.cookies.clear()
        super().close()
