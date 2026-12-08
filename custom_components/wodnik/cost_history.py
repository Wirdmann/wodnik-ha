"""Monthly IBO analysis amounts, independent from invoices and payments."""
from calendar import monthrange
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from .models import DataError

WARSAW = ZoneInfo("Europe/Warsaw")
CENT = Decimal("0.01")
LABELS = {"water": "Woda", "sewage": "Ścieki", "fixed": "Opłata stała (utrz.)"}
NAMES = {"water": "Wodnik – koszty wody według IBO",
         "sewage": "Wodnik – koszty ścieków według IBO",
         "fixed": "Wodnik – opłaty stałe według IBO"}
BATCH_SIZE = 6


def normalize_costs(costs):
    """Recognize only verified labels. An omitted component in a nonempty
    recognized analysis is treated as zero; an empty/unknown response is not.
    """
    if not costs or any(label not in LABELS.values() for label in costs):
        raise DataError("Nieznany sklad analizy IBO")
    result = {}
    for key, label in LABELS.items():
        value = Decimal(costs.get(label, 0))
        if not value.is_finite() or value != value.quantize(CENT):
            raise DataError("Niepoprawna kwota analizy IBO")
        result[key] = value.quantize(CENT)
    return result


def component_value(costs, key):
    try:
        return normalize_costs(costs)[key]
    except (DataError, KeyError, TypeError, ArithmeticError):
        return None


def closed_months(first, today):
    """Calendar months starting at the first known invoice, excluding current month."""
    if first is None or first > today:
        return ()
    cursor = first.replace(day=1)
    result = []
    while cursor < today.replace(day=1):
        end = cursor.replace(day=monthrange(cursor.year, cursor.month)[1])
        result.append((cursor.isoformat()[:7], cursor, end))
        if len(result) > 600:
            raise DataError("Zbyt dluga historia analiz")
        cursor = end + timedelta(days=1)
    return tuple(result)


def monthly_cost_rows(months, cached):
    """Only import the contiguous confirmed prefix, dated at each month's end."""
    if not months or months[0][0] not in cached:
        return {}
    first = months[0][1]
    baseline = datetime.combine(first, time.min, tzinfo=WARSAW).astimezone(timezone.utc) - timedelta(hours=1)
    result = {key: [{"start": baseline, "state": 0.0, "sum": 0.0}] for key in LABELS}
    running = {key: Decimal(0) for key in LABELS}
    for month, _, end in months:
        if month not in cached:
            break
        values = cached[month]
        if set(values) != set(LABELS):
            raise DataError("Niepoprawny zapis historii analiz")
        start = datetime.combine(end, time.min, tzinfo=WARSAW).astimezone(timezone.utc)
        for key in LABELS:
            value = Decimal(values[key])
            if not value.is_finite() or value != value.quantize(CENT):
                raise DataError("Niepoprawny zapis kwoty")
            running[key] += value
            result[key].append({"start": start, "state": float(running[key]), "sum": float(running[key])})
    return {key: tuple(rows) for key, rows in result.items()}
