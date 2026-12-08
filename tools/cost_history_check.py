"""Read-only local diagnostic. No credentials, documents or session data saved."""
from calendar import monthrange
from datetime import date, datetime, timedelta
from decimal import Decimal
from getpass import getpass
from time import sleep
from zoneinfo import ZoneInfo
import re

from custom_components.wodnik.api import WodnikClient
from custom_components.wodnik.models import Invoice, Payment, invoice_total, payment_total


def month_bounds(day, today):
    return day.replace(day=1), min(today, day.replace(day=monthrange(day.year, day.month)[1]))


def label_for_output(label):
    # Report generic cost labels only, not unexpected identifiers or addresses.
    if len(label) <= 80 and re.fullmatch(r"[a-zA-ZąćęłńóśźżĄĆĘŁŃÓŚŹŻ /()_-]+", label):
        if any(word in label.casefold() for word in ("wod", "ściek", "sciek", "abon", "opłat", "oplat", "stał", "stal")):
            return label
    return "[inna kategoria]"


def main():
    today = datetime.now(ZoneInfo("Europe/Warsaw")).date()
    print("WODNIK HA – TEST HISTORYCZNYCH KOSZTÓW")
    client = WodnikClient(getpass("Kod klienta: ").strip(), getpass("Haslo: "))
    try:
        invoices = tuple(Invoice.from_row(row) for row in client.get_invoices())
        payments = tuple(Payment.from_row(row) for row in client.get_payments())
        print("Faktury:", len(invoices), "| Wplaty:", len(payments))
        if not invoices:
            print("Brak faktur – nie mozna porownac historii kosztow.")
            return 1
        first = min(row.issued for row in invoices)
        print("Pierwsza data wystawienia:", first.isoformat())
        previous = today.replace(day=1) - timedelta(days=1)
        periods = [
            ("Poprzedni miesiac", *month_bounds(previous, today)),
            ("Biezacy miesiac", *month_bounds(today, today)),
            ("Biezacy rok", today.replace(month=1, day=1), today),
            ("Poprzedni rok", date(today.year-1, 1, 1), date(today.year-1, 12, 31)),
            ("Pierwszy miesiac faktur", *month_bounds(first, today)),
        ]
        # Find at most one complete month without invoices inside known history.
        current = first.replace(day=1)
        occupied = {(row.issued.year, row.issued.month) for row in invoices}
        while current < today.replace(day=1):
            if (current.year, current.month) not in occupied:
                periods.append(("Miesiac bez faktur", *month_bounds(current, today)))
                break
            current = (current.replace(day=28) + timedelta(days=4)).replace(day=1)
        checked = set()
        for title, start, end in periods:
            if (start, end) in checked:
                continue
            checked.add((start, end))
            print(f"\n{title}: {start} – {end}", flush=True)
            gross = invoice_total(invoices, start, end)
            paid = payment_total(payments, start, end)
            print(f"  Faktury brutto: {gross:.2f} PLN")
            print(f"  Wplaty: {paid:.2f} PLN")
            try:
                costs = client.get_analysis(start, end)
                total = sum(costs.values(), Decimal(0))
                for label, amount in costs.items():
                    print(f"  {label_for_output(label)}: {amount:.2f} PLN")
                print(f"  Suma analizy IBO: {total:.2f} PLN")
                print(f"  Roznica analiza minus faktury: {total-gross:+.2f} PLN")
            except Exception as err:
                print("  ANALIZA NIEDOSTEPNA:", type(err).__name__)
            sleep(1)
        print("\nKONIEC – wynik diagnostyczny, bez zapisu w HA.")
        return 0
    except Exception as err:
        print("BLAD:", type(err).__name__)
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
