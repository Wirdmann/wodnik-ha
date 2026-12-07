"""Synchronous WODNIK IBO client; call from an executor in Home Assistant."""
from __future__ import annotations

import ast
import json
import math
import re
import time
from datetime import date, datetime, timezone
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


def parse_outstanding_rows(table):
    """Select by header, excluding checkbox and adaptive detail columns."""
    header = table.select_one('tr[id$="DXHeadersRow0"]')
    if header is None:
        raise ParseError("Brak naglowkow naleznosci")
    labels = [cell.get_text(" ", strip=True).casefold()
              for cell in header.find_all("th", recursive=False)]
    required = ("nr dokumentu", "termin płatności", "kwota należności", "pozostało do zapłaty")
    if any(labels.count(label) != 1 for label in required):
        raise ParseError("Nieznany uklad kolumn naleznosci")
    indexes = [labels.index(label) for label in required]
    rows = []
    for row in table.select("tr"):
        if "DXDataRow" not in row.get("id", ""):
            continue
        cells = row.find_all("td", recursive=False)
        if len(cells) <= max(indexes):
            raise ParseError("Niepelny wiersz naleznosci")
        rows.append([cells[index].get_text(" ", strip=True) for index in indexes])
    return rows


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
            raise ParseError("Nie rozpoznano formularza logowania")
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
            if is_login(response):
                raise AuthenticationError("Logowanie nie zostalo potwierdzone")
            raise ParseError("Nieoczekiwana odpowiedz logowania")
        page = self._request("GET", "Default.aspx")
        self._check_status(page)
        if is_login(page):
            self._session.cookies.clear()
            raise AuthenticationError("Nie potwierdzono sesji klienta")
        if "Wyloguj" not in BeautifulSoup(page.text, "html.parser").get_text(" ", strip=True):
            self._session.cookies.clear()
            raise ParseError("Nie rozpoznano strony klienta")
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


    def get_outstanding(self):
        return self._recover(self._outstanding)

    def _outstanding(self):
        soup = BeautifulSoup(self._get("NiezaplaconePlatnosci.aspx").text, "html.parser")
        table = soup.select_one('[id$="gvNaleznosci_DXMainTable"]')
        if table is None:
            raise ParseError("Brak tabeli naleznosci")
        rows = parse_outstanding_rows(table)
        amount_due = money(self._value(soup, "XDoZaplaty"))
        overpayment = money(self._value(soup, "XNadplata"))
        if amount_due < 0 or overpayment < 0:
            raise ParseError("Niepoprawna kwota naleznosci")
        if not rows and (amount_due != 0 or not (
            table.select_one('[id*="DXEmptyRow"], [class*="EmptyDataRow"]')
            or any(marker in table.get_text(" ", strip=True).casefold()
                   for marker in ("no data to display", "brak danych", "brak rekordów"))
        )):
            raise ParseError("Niepotwierdzona pusta lista naleznosci")
        return {
            "amount_due": amount_due,
            "overpayment": overpayment,
            "balance": money(self._value(soup, "XSaldo")),
            "status": self._value(soup, "XSaldoOpis"),
            "documents_on_page": rows,
        }

    @staticmethod
    def _value(soup, suffix, *, optional=False):
        element = soup.select_one(f'[id$="_{suffix}"], [id="{suffix}"]')
        if element is not None:
            value = element.get("value", "") if element.name == "input" else element.get_text(" ", strip=True)
            if value:
                return value
        if optional:
            return None
        raise ParseError("Brak wymaganego pola: " + suffix)

    @staticmethod
    def _items(source, control=None):
        if control:
            start = re.search(r"'uniqueID'\s*:\s*'" + re.escape(control) + r"'", source)
            if not start:
                return []
            source = source[start.end():]
        matches = re.findall(r"'itemsInfo'\s*:\s*(\[\s*(?:\{.*?\}\s*,?\s*)*\])", source, re.DOTALL)
        items = []
        for match in matches:
            try:
                values = ast.literal_eval(match)
            except (ValueError, SyntaxError):
                continue
            items.extend(item for item in values if isinstance(item, dict)
                         and "value" in item and "text" in item)
            if control:
                break
        return items

    def discover_services(self):
        return self._recover(self._discover_services)

    def _discover_services(self):
        object_control = PREFIX + "XListaObiekt"
        service_control = PREFIX + "ctl00$PC_0$XListaFormul"
        source = self._get("Posesje.aspx").text
        objects = self._items(source, object_control + "$L")
        if not objects:
            raise ParseError("Nie rozpoznano listy posesji")
        services = set()
        for item in objects:
            source = self._get("Posesje.aspx").text
            soup = BeautifulSoup(source, "html.parser")
            payload = form_payload(soup, "N3")
            object_id = str(item["value"])
            object_text = str(item["text"])
            if not object_id.isascii() or not object_id.isdigit():
                raise ParseError("Niepoprawny identyfikator posesji")
            payload.update({
                "__EVENTTARGET": object_control,
                "__EVENTARGUMENT": "",
                object_control: object_text,
                object_control + "$State": state({"rawValue": object_text}),
                object_control + "$L": object_id,
                "XListaObiekt_VI": object_id,
                TAB_CONTROL: state({"activeTabIndex": 1}),
                service_control: "",
                service_control + "$State": state({"rawValue": ""}),
            })
            response = self._post("Posesje.aspx", payload, redirects=True)
            items = self._items(response.text, service_control + "$L")
            for service in items:
                identifier = str(service["value"])
                if identifier.isascii() and identifier.isdigit():
                    services.add(identifier)
        if not services:
            for item in self._items(self._get("Uslugi.aspx").text):
                label = str(item["text"]).casefold()
                identifier = str(item["value"])
                if identifier.isascii() and identifier.isdigit() and (
                    "wod/kan" in label or "wodomierz" in label
                ):
                    services.add(identifier)
        if not services:
            raise ParseError("Nie wykryto uslug")
        return sorted(services)

    @staticmethod
    def _service_id(service_id):
        if not isinstance(service_id, str) or not service_id.isascii() or not service_id.isdigit():
            raise ParseError("Niepoprawny identyfikator uslugi")
        return service_id

    def get_service(self, service_id):
        return self._recover(self._service, self._service_id(service_id))

    def _service(self, service_id):
        soup = BeautifulSoup(self._get("Uslugi.aspx?id=" + service_id).text, "html.parser")
        tariffs = {}
        for label, prefix in (("water", "XWoda"), ("sewage", "XScieki"), ("fixed", "XAbo")):
            price = self._value(soup, prefix + "Cena", optional=True)
            if price is not None:
                tariffs[label] = {
                    "price": money(price),
                    "unit": self._value(soup, prefix + "JM", optional=True),
                    "vat": self._value(soup, prefix + "VAT", optional=True),
                    "tariff": self._value(soup, prefix + "PozCennika", optional=True),
                }
        number = self._value(soup, "XWodNr", optional=True)
        meter = None
        if number is not None:
            try:
                meter = {
                    "number": number,
                    "reading": money(self._value(soup, "XWodOdczytBiezacy")),
                    "reading_date": datetime.strptime(self._value(soup, "XWodDataBiezaca"), "%d.%m.%Y").date(),
                    "legalization_date": datetime.strptime(self._value(soup, "xWodDataLeg"), "%d.%m.%Y").date(),
                    "range": self._value(soup, "XWodZakresLicz", optional=True),
                }
            except ValueError:
                raise ParseError("Niepoprawna data wodomierza") from None
        if meter is None and not tariffs:
            raise ParseError("Nie rozpoznano szczegolow uslugi")
        return {"service_id": service_id, "meter": meter, "tariffs": tariffs}

    def _cost_json(self, endpoint, referer):
        response = self._request("GET", endpoint, headers={
            "Referer": BASE + referer,
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/javascript, */*; q=0.01",
        })
        if is_login(response):
            raise SessionExpired("Sesja wygasla")
        self._check_status(response)
        try:
            values = response.json(parse_float=Decimal)
            if not isinstance(values, list) or not values:
                raise ValueError
            result = {}
            for item in values:
                label = item["lab"]
                amount = Decimal(str(item["val"]))
                if not isinstance(label, str) or not label.strip() or label in result or not amount.is_finite():
                    raise ValueError
                result[label] = amount
            return result
        except (ValueError, TypeError, KeyError, ArithmeticError):
            raise ParseError("Niepoprawne dane kosztow JSON") from None

    def get_cost_structure(self, service_id):
        return self._recover(self._cost_structure, self._service_id(service_id))

    def _cost_structure(self, service_id):
        referer = "KosztyFormula.aspx?id=" + service_id
        self._get(referer)
        return self._cost_json("wykresy/DaneKosztyFormula.aspx?id=" + service_id, referer)

    @staticmethod
    def _date_fields(payload, name, day):
        calendar_date = day.strftime("%m/%d/%Y")
        timestamp = int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp() * 1000)
        payload[name] = day.strftime("%d.%m.%Y")
        payload[name + "$State"] = state({
            "rawValue": str(timestamp), "useMinDateInsteadOfNull": False, "validationState": "",
        })
        payload[name + "$C"] = state({
            "visibleDate": calendar_date, "initialVisibleDate": calendar_date,
            "selectedDates": [calendar_date],
        })

    def get_analysis(self, start, end):
        if type(start) is not date or type(end) is not date or start > end:
            raise ParseError("Niepoprawny zakres dat")
        return self._recover(self._analysis, start, end)

    def _analysis(self, start, end):
        soup = BeautifulSoup(self._get("Analizy.aspx").text, "html.parser")
        payload = form_payload(soup, "N6")
        prefix = PREFIX + "ctl00$"
        self._date_fields(payload, prefix + "xDataOd", start)
        self._date_fields(payload, prefix + "xDataDo", end)
        payload.update({"__EVENTTARGET": "", "__EVENTARGUMENT": "", prefix + "xOdswiez": "Odśwież"})
        response = self._post("Analizy.aspx", payload, redirects=True)
        soup = BeautifulSoup(response.text, "html.parser")
        for name, expected in ((prefix + "xDataOd", start), (prefix + "xDataDo", end)):
            field = soup.find("input", attrs={"name": name})
            if field is None or field.get("value", "").strip() != expected.strftime("%d.%m.%Y"):
                raise ParseError("Serwer nie potwierdzil zakresu dat")
        return self._cost_json("wykresy/DaneAnalizy.aspx", "Analizy.aspx")
