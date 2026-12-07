"""Run locally: python -m tools.live_check. No data are saved."""
from datetime import datetime, timedelta
from getpass import getpass
from zoneinfo import ZoneInfo

from custom_components.wodnik.api import WodnikClient, WodnikError, ParseError
from custom_components.wodnik.models import Invoice, Payment, Reading
from custom_components.wodnik.history import billing_history, meter_history
from custom_components.wodnik.reminders import payment_positions
from custom_components.wodnik.outages import fetch_notices


def main():
    print("WODNIK HA - TEST SCALONEGO KLIENTA")
    username = getpass("Kod klienta: ").strip()
    password = getpass("Haslo: ")
    client = WodnikClient(username, password)
    del username, password
    results = []

    def step(name, operation):
        print("\n" + name, flush=True)
        try:
            result = operation()
        except WodnikError as err:
            print("BLAD:", type(err).__name__, str(err))
            results.append(False)
            return None
        except Exception as err:
            print("BLAD:", type(err).__name__)
            results.append(False)
            return None
        results.append(True)
        print("OK", flush=True)
        return result

    today = datetime.now(ZoneInfo("Europe/Warsaw")).date()

    def history(fetch, model):
        rows = [model.from_row(row) for row in fetch()]
        summary = billing_history(rows, today)
        print("Liczba dokumentow:", summary.count)
        return summary

    def outstanding():
        data = client.get_outstanding()
        if payment_positions(data) is None:
            raise ParseError("Naleznosci nie uzgodnily sie z lista dokumentow")
        print("Liczba pozycji:", len(data["documents_on_page"]))
        return data

    try:
        if step("01 Logowanie i saldo", client.get_balance) is None:
            return 1
        step("02 Faktury i modele", lambda: history(client.get_invoices, Invoice))
        step("03 Wplaty i modele", lambda: history(client.get_payments, Payment))
        step("04 Naleznosci", outstanding)
        services = step("05 Wykrywanie uslug", client.discover_services)
        if services:
            print("Liczba uslug:", len(services))
            for index, sid in enumerate(services, 1):
                detail = step(f"06 Usługa {index}: wodomierz i taryfy", lambda: client.get_service(sid))
                if detail is not None and detail.get("meter") is not None:
                    def readings():
                        result = meter_history(Reading.from_row(row) for row in client.get_readings(sid))
                        print("Liczba odczytow:", len(result.readings))
                        print("Niejednoznaczne okresy:", result.unknown_intervals)
                        return result
                    step(f"07 Usługa {index}: historia wodomierza", readings)
                step(f"08 Usługa {index}: struktura kosztow", lambda: client.get_cost_structure(sid))
        else:
            print("Pominieto testy poszczegolnych uslug.")
        prev_end = today.replace(day=1) - timedelta(days=1)
        step("09 Analiza kosztow: poprzedni miesiac",
             lambda: client.get_analysis(prev_end.replace(day=1), prev_end))
        step("10 Analiza kosztow: biezacy rok",
             lambda: client.get_analysis(today.replace(month=1, day=1), today))

        def recovery():
            before = client.get_balance()
            client._session.cookies.clear()
            after = client.get_balance()
            print("Saldo zgodne:", before == after)
            return True

        step("11 Odzyskanie sesji po usunieciu cookies", recovery)
        def notices():
            rows = fetch_notices()
            print("Liczba komunikatow:", len(rows))
            return rows
        step("12 Publiczne komunikaty", notices)
        print("\nZaliczone:", sum(results), "/", len(results))
        return 0 if all(results) else 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
