import pytest

from custom_components.wodnik.api import (
    ParseError, callback_command, decode_callback, money,
)
from custom_components.wodnik.secure_client import SecurityError, checked_url


def test_empty_keys_callback_matches_protocol():
    assert callback_command({"keys": []}, 1) == (
        "c0:KV|2;[];CT|2;{};GB|20;12|PAGERONCLICK3|PN1;"
    )


def test_callback_with_dynamic_keys():
    assert callback_command({"keys": ["123", "456"]}, 2) == (
        'c1:KV|13;["123","456"];CT|2;{};GB|20;12|PAGERONCLICK3|PN2;'
    )


@pytest.mark.parametrize("token", ["", "TEST_TOKEN"])
def test_callback_envelopes(token):
    payload = {"__EVENTVALIDATION": "OLD"}
    source = f"{len(token)}|{token}/*DX*/(" + (
        "{'id':0,'result':{'stateObject':{'keys':[]},'html':'<div>test</div>'}})"
    )
    result = decode_callback(source, payload)
    assert result["html"] == "<div>test</div>"
    assert payload["__EVENTVALIDATION"] == (token or "OLD")


@pytest.mark.parametrize("source", ["<html>error</html>", "100|short", "0|/*DX*/(invalid)"])
def test_invalid_callback(source):
    with pytest.raises(ParseError):
        decode_callback(source, {})


@pytest.mark.parametrize("method,url", [
    ("GET", "http://ibo.wodnik.net.pl/client/Default.aspx"),
    ("GET", "https://example.com/client/Default.aspx"),
    ("GET", "https://ibo.wodnik.net.pl:444/client/Default.aspx"),
    ("POST", "https://ibo.wodnik.net.pl/client/FormularzZgloszeniaWybor.aspx"),
    ("POST", "https://ibo.wodnik.net.pl/client/Platnosci.aspx"),
    ("POST", "https://ibo.wodnik.net.pl/client/ZmianaHasla.aspx"),
    ("GET", "https://ibo.wodnik.net.pl/client/Default.aspx?next=test"),
    ("GET", "https://ibo.wodnik.net.pl/client/Uslugi.aspx?id=1&id=2"),
    ("GET", "https://ibo.wodnik.net.pl/client/Uslugi.aspx?id=abc"),
])
def test_blocked_routes(method, url):
    with pytest.raises(SecurityError):
        checked_url(method, url)


def test_confirmed_read_only_routes():
    assert checked_url("GET", "https://ibo.wodnik.net.pl/client/Uslugi.aspx?id=123") == "/client/Uslugi.aspx"
    assert checked_url("POST", "https://ibo.wodnik.net.pl/client/HistoriaOdczytu.aspx?id=123") == "/client/HistoriaOdczytu.aspx"


def test_money():
    assert str(money("1 234,50 zł")) == "1234.50"


def test_post_only_known_navigation():
    from urllib.parse import urlencode
    from custom_components.wodnik.secure_client import checked_post
    path = "/client/Faktury.aspx"
    body = {"__CALLBACKID": "ctl00$ContentPlaceHolder1$BootstrapGridView1",
            "__CALLBACKPARAM": callback_command({"keys": []}, 1)}
    checked_post(path, urlencode(body))
    for modified in ({**body, "__EVENTTARGET": "UnknownAction"},
                     {**body, "__CALLBACKPARAM": "UNKNOWN"},
                     {**body, "__CALLBACKID": "other"}):
        with pytest.raises(SecurityError):
            checked_post(path, urlencode(modified))
