"""Synchronous WODNIK IBO client; call from an executor in Home Assistant."""
from __future__ import annotations

import ast
import json
import math
import re
import time
from datetime import datetime
from decimal import Decimal
from urllib.parse import parse_qs, urlparse, urlsplit

import requests
from bs4 import BeautifulSoup

from .secure_client import BASE, ReadOnlySession, SecurityError

PREFIX = "ctl00$ContentPlaceHolder1$"
INVOICE_GRID = PREFIX + "BootstrapGridView1"
PAYMENT_GRID = PREFIX + "ctl00$PC_0$gvNadplaty"
DEBT_GRID = PREFIX + "ctl00$PC_0$gvNaleznosci"
READING_GRID = PREFIX + "GridView"
TAB_CONTROL = PREFIX + "ctl00$PC_0"
TIMEOUT = (15, 90)


class WodnikError(Exception):
    """Safe error message without account data."""


class AuthenticationError(WodnikError):
    """Login could not be confirmed."""


class SessionExpired(WodnikError):
    """The protected endpoint requires authentication."""


class ConnectionError(WodnikError):
    """The portal is unavailable."""


class ParseError(WodnikError):
    """Unexpected portal data."""


def state(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace('"', '&quot;')


def money(value):
    try:
        cleaned = re.sub(r"\s+", "", value.replace("zł", "").replace("zl", ""))
        result = Decimal(cleaned.replace(",", "."))
        if not result.is_finite():
            raise ValueError
        return result
    except (ArithmeticError, ValueError, AttributeError):
        raise ParseError("Niepoprawna kwota lub odczyt") from None


def hidden_fields(soup):
    return {f["name"]: f.get("value", "") for f in soup.select('input[type="hidden"][name]')}


def resources(soup, tag, attr):
    result = []
    for element in soup.find_all(tag):
        url = element.get(attr, "")
        if "DXR.axd" not in url:
            continue
        value = parse_qs(urlparse(url).query).get("r", [""])[0].split("-")[0]
        for item in value.split(","):
            if re.fullmatch(r"\d+_\d+", item) and item not in result:
                result.append(item)
    return ",".join(result)


def control_state(source, control, next_field):
    pattern = (r"'uniqueID'\s*:\s*'" + re.escape(control)
               + r"'\s*,\s*'stateObject'\s*:\s*(\{.*?\})\s*,\s*'"
               + re.escape(next_field) + r"'")
    match = re.search(pattern, source, re.DOTALL)
    if not match:
        raise ParseError("Nie znaleziono stanu kontrolki")
    try:
        result = ast.literal_eval(match.group(1))
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (SyntaxError, ValueError, TypeError):
        raise ParseError("Niepoprawny stan kontrolki") from None


def grid_state(source, control):
    result = control_state(source, control, "callBacksEnabled")
    result.setdefault("toolbar", "{}")
    return result


def pager_state(source, control):
    return control_state(source, control + "$DXPagerBottom", "enableAdaptivity")


def parse_rows(source, control, columns):
    soup = BeautifulSoup(source, "html.parser")
    table = soup.find("table", id=control.replace("$", "_") + "_DXMainTable")
    if table is None:
        raise ParseError("Nie znaleziono tabeli")
    result = []
    for row in table.select("tr"):
        if "DXDataRow" not in row.get("id", ""):
            continue
        cells = [c.get_text(" ", strip=True) for c in row.find_all("td", recursive=False)]
        if len(cells) < columns:
            raise ParseError("Niepelny wiersz tabeli")
        result.append(cells[:columns])
    return result


def decode_callback(source, payload):
    """Parse both zero-length and nonzero ASP.NET validation envelopes."""
    source = source.lstrip("\ufeff").strip()
    envelope = re.match(r"^(\d+)\|", source)
    if not envelope:
        raise ParseError("Nieznany naglowek ASP.NET")
    length = int(envelope.group(1))
    offset = envelope.end()
    if length > len(source) - offset:
        raise ParseError("Niepoprawna dlugosc naglowka ASP.NET")
    if length:
        payload["__EVENTVALIDATION"] = source[offset:offset + length]
    source = source[offset + length:].strip()
    match = re.fullmatch(r"/\*DX\*/\((.*)\)\s*;?", source, re.DOTALL)
    if not match:
        raise ParseError("Nieznany format odpowiedzi DevExpress")
    try:
        obj = ast.literal_eval(match.group(1).replace(r"\/", "/").replace(r"\-", "-"))
        result = obj["result"]
        if not isinstance(result["html"], str) or not isinstance(result["stateObject"], dict):
            raise ValueError
        return result
    except (SyntaxError, ValueError, KeyError, TypeError):
        raise ParseError("Niepoprawne dane callback") from None


def callback_command(grid, page):
    keys = json.dumps(grid.get("keys", []), ensure_ascii=False, separators=(",", ":"))
    argument = f"PN{page}"
    command = f"12|PAGERONCLICK{len(argument)}|{argument}"
    return f"c{page - 1}:KV|{len(keys)};{keys};CT|2;{{}};GB|{len(command)};{command};"


def form_payload(soup, node, *, payments=False):
    payload = hidden_fields(soup)
    payload["DXScript"] = resources(soup, "script", "src")
    payload["DXCss"] = resources(soup, "link", "href")
    payload["ctl00$ctl14"] = state({"selectedItemIndexPath": "", "checkedState": ""})
    payload["ctl00$SideBar$navTreeView"] = state({
        "nodesState": [{"N5": "T" if payments else "", "N1": "", "N7": ""}, node, {}]
    })
    return payload


def is_login(response):
    return (urlsplit(response.url).path.lower().endswith("/login.aspx")
            or response.status_code == 401
            or bool(BeautifulSoup(response.text, "html.parser").select_one(
                'input[name="tbPassword"]')))


class WodnikClient:
    """One local session; serialize calls to this instance."""

    def __init__(self, username, password):
        self._username = username.strip()
        self._password = password
        self._session = ReadOnlySession()
        self._authenticated = False

    def close(self):
        self._authenticated = False
        self._password = None
        self._username = None
        self._session.close()

    def _request(self, method, endpoint, **kwargs):
        attempts = 3 if method == "GET" else 1
        for attempt in range(attempts):
            try:
                response = self._session.request(method, BASE + endpoint, timeout=TIMEOUT, **kwargs)
                if method == "GET" and response.status_code in (502, 503, 504) and attempt + 1 < attempts:
                    response.close()
                    time.sleep(3 * (attempt + 1))
                    continue
                return response
            except SecurityError:
                raise
            except requests.exceptions.SSLError:
                raise ConnectionError("Blad weryfikacji TLS") from None
            except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
                if attempt + 1 == attempts:
                    raise ConnectionError("Portal nie odpowiedzial") from None
                time.sleep(3 * (attempt + 1))
            except requests.RequestException:
                raise ConnectionError("Blad komunikacji z portalem") from None
        raise ConnectionError("Portal nie odpowiedzial")

    @staticmethod
    def _check_status(response):
        if response.status_code >= 400:
            raise ConnectionError(f"Portal zwrocil HTTP {response.status_code}")

    def login(self):
        self._authenticated = False
        self._session.cookies.clear()
        if not self._username or not self._password:
            raise AuthenticationError("Brak danych logowania")
        response = self._request("GET", "Login.aspx")
        self._check_status(response)
        soup = BeautifulSoup(response.text, "html.parser")
        form = soup.find("form", id="form1")
        if form is None or not form.select_one('input[name="tbPassword"]'):
            raise AuthenticationError("Nie rozpoznano formularza logowania")
        payload = hidden_fields(form)
        payload.update({
            "tbUserName": self._username,
            "tbPassword": self._password,
            "tbUserName$State": state({"rawValue": self._username, "validationState": ""}),
            "tbPassword$State": state({"validationState": ""}),
            "cbShowPassword": "U", "btLogin": "Zaloguj",
            "DXScript": resources(soup, "script", "src") or (
                "1_9,1_62,1_10,1_253,1_11,1_12,1_181,1_182,23_0,23_1,"
                "23_30,1_21,1_13,1_186,23_33,1_180,23_31"),
            "DXCss": resources(soup, "link", "href") or "23_80,23_88,1_66,1_67,1_68,1_207,1_204",
        })
        try:
            response = self._request("POST", "Login.aspx", data=payload,
                                     headers={"Referer": BASE + "Login.aspx"},
                                     allow_redirects=False)
        finally:
            payload.clear()
        self._check_status(response)
        if response.status_code != 302:
            self._session.cookies.clear()
            raise AuthenticationError("Logowanie nie zostalo potwierdzone")
        page = self._request("GET", "Default.aspx")
        self._check_status(page)
        if is_login(page) or "Wyloguj" not in BeautifulSoup(page.text, "html.parser").get_text(" ", strip=True):
            self._session.cookies.clear()
            raise AuthenticationError("Nie potwierdzono sesji klienta")
        self._authenticated = True

    def _get(self, endpoint):
        response = self._request("GET", endpoint)
        if is_login(response):
            raise SessionExpired("Sesja wygasla")
        self._check_status(response)
        return response

    def _post(self, endpoint, payload, *, redirects=False):
        response = self._request("POST", endpoint, data=payload, allow_redirects=redirects,
                                 headers={"Referer": BASE + endpoint, "Origin": BASE.split("/client/")[0]})
        if is_login(response):
            raise SessionExpired("Sesja wygasla")
        if response.is_redirect:
            if "Login.aspx" in response.headers.get("Location", ""):
                raise SessionExpired("Sesja wygasla")
            raise ParseError("Nieoczekiwane przekierowanie")
        self._check_status(response)
        return response

    def _recover(self, operation, *args):
        if not self._authenticated:
            self.login()
        try:
            return operation(*args)
        except SessionExpired:
            self._authenticated = False
            self.login()
            try:
                return operation(*args)
            except SessionExpired:
                self._authenticated = False
                raise AuthenticationError("Nie udalo sie odzyskac sesji") from None

    def get_balance(self):
        return self._recover(self._balance)

    def _balance(self):
        soup = BeautifulSoup(self._get("Default.aspx").text, "html.parser")
        text = soup.get_text(" ", strip=True)
        match = re.search(r"Saldo rozlicze[nń] na dzie[nń]\s+(\d{1,2}\.\d{1,2}\.\d{4})\s+wynosi\s+([\d\s,.-]+)\s*zł\s*(?:\(([^)]*)\))?", text, re.IGNORECASE)
        if not match:
            raise ParseError("Nie znaleziono salda")
        return {"date": datetime.strptime(match[1], "%d.%m.%Y").date(),
                "amount": money(match[2]), "status": (match[3] or "").strip()}

    def get_invoices(self):
        return self._recover(self._history, "Faktury.aspx", INVOICE_GRID, 6)

    def get_payments(self):
        return self._recover(self._history, "WszystkiePlatnosci.aspx", PAYMENT_GRID, 4)

    def get_readings(self, service_id):
        if not isinstance(service_id, str) or not service_id.isascii() or not service_id.isdigit():
            raise ParseError("Niepoprawny identyfikator uslugi")
        return self._recover(self._history, "HistoriaOdczytu.aspx?id=" + service_id, READING_GRID, 3)

    def _history(self, endpoint, control, columns):
        source = self._get(endpoint).text
        soup = BeautifulSoup(source, "html.parser")
        payments = endpoint == "WszystkiePlatnosci.aspx"
        readings = endpoint.startswith("HistoriaOdczytu.aspx?")
        payload = form_payload(soup, "N5_2" if payments else "" if readings else "N4", payments=payments)
        if readings:
            payload[PREFIX + "xIdFormuly"] = parse_qs(urlsplit(endpoint).query)["id"][0]
        if payments:
            payload[TAB_CONTROL] = state({"activeTabIndex": 1})
            payload[DEBT_GRID] = state(grid_state(source, DEBT_GRID))
            payload[DEBT_GRID + "$DXPagerBottom"] = state(pager_state(source, DEBT_GRID))

        grid = grid_state(source, control)
        pager = pager_state(source, control)
        total = int(pager["itemCount"])
        per_page = int(pager["itemsPerPage"])
        if total < 0 or per_page <= 0 or int(pager["pageIndex"]) != 0:
            raise ParseError("Niepoprawny stan paginacji")
        pages = math.ceil(total / per_page)
        if pages > 100:
            raise ParseError("Przekroczono limit stron")
        rows = []
        seen = set()

        def append(items, page, current_grid):
            if len(items) != min(per_page, total - page * per_page):
                raise ParseError("Niepelna strona dokumentow")
            keys = current_grid.get("keys", [])
            for idx, item in enumerate(items):
                key = str(keys[idx]) if len(keys) == len(items) else tuple(item) if readings else item[0]
                if key in seen:
                    raise ParseError("Powtorzony rekord")
                seen.add(key)
                rows.append(item)

        append(parse_rows(source, control, columns), 0, grid)
        for page in range(1, pages):
            payload[control] = state(grid)
            payload[control + "$DXPagerBottom"] = state(pager)
            payload["__CALLBACKID"] = control
            payload["__CALLBACKPARAM"] = callback_command(grid, page)
            time.sleep(1)
            response = self._post(endpoint, payload)
            result = decode_callback(response.text, payload)
            fragment = result["html"]
            pager = pager_state(fragment, control)
            if (int(pager["pageIndex"]) != page or int(pager["itemCount"]) != total
                    or int(pager["itemsPerPage"]) != per_page):
                raise ParseError("Stan tabeli zmienil sie podczas odczytu")
            grid = result["stateObject"]
            grid.setdefault("toolbar", "{}")
            append(parse_rows(fragment, control, columns), page, grid)
        if len(rows) != total:
            raise ParseError("Niepelna historia")
        return rows
