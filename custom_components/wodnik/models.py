"""Typed portal records and conservative interval calculations."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
import re
from collections.abc import Iterable, Sequence

ZERO = Decimal("0")


class DataError(ValueError):
    """Unexpected or inconsistent portal record."""


def parse_date(value: str) -> date:
    try:
        return datetime.strptime(value.strip(), "%d.%m.%Y").date()
    except (ValueError, AttributeError):
        raise DataError("Niepoprawna data dokumentu") from None


def parse_amount(value: str) -> Decimal:
    try:
        amount = Decimal(re.sub(r"\s+", "", value.replace("zł", "").replace("zl", "")).replace(",", "."))
        if not amount.is_finite():
            raise ValueError
        return amount
    except (ArithmeticError, ValueError, AttributeError):
        raise DataError("Niepoprawna wartosc liczbowa") from None


def require_columns(row: Sequence[str], count: int) -> None:
    if len(row) < count:
        raise DataError("Niepelny rekord portalu")


@dataclass(frozen=True, slots=True)
class Invoice:
    number: str
    issued: date
    due: date
    net: Decimal
    vat: Decimal
    gross: Decimal

    @classmethod
    def from_row(cls, row: Sequence[str]) -> Invoice:
        require_columns(row, 6)
        return cls(row[0], parse_date(row[1]), parse_date(row[2]),
                   parse_amount(row[3]), parse_amount(row[4]), parse_amount(row[5]))


@dataclass(frozen=True, slots=True)
class Payment:
    number: str
    booked: date
    amount: Decimal
    unallocated: Decimal

    @classmethod
    def from_row(cls, row: Sequence[str]) -> Payment:
        require_columns(row, 4)
        return cls(row[0], parse_date(row[1]), parse_amount(row[2]), parse_amount(row[3]))


@dataclass(frozen=True, slots=True)
class Outstanding:
    number: str
    due: date
    original: Decimal
    remaining: Decimal

    @classmethod
    def from_row(cls, row: Sequence[str]) -> Outstanding:
        if len(row) != 4 or not row[0].strip():
            raise DataError("Niepoprawny rekord naleznosci")
        return cls(row[0], parse_date(row[1]), parse_amount(row[2]), parse_amount(row[3]))

    def is_overdue(self, today: date) -> bool:
        return self.remaining > ZERO and self.due < today


@dataclass(frozen=True, slots=True)
class Reading:
    day: date
    value: Decimal
    status: str

    @classmethod
    def from_row(cls, row: Sequence[str]) -> Reading:
        require_columns(row, 3)
        value = parse_amount(row[1])
        if value < ZERO:
            raise DataError("Ujemny stan wodomierza")
        return cls(parse_date(row[0]), value, row[2].strip())

    @property
    def marks_meter_change(self) -> bool:
        status = self.status.casefold()
        return any(word in status for word in ("montaż", "montaz", "wymian", "demontaż", "demontaz"))


@dataclass(frozen=True, slots=True)
class UsageInterval:
    start: date
    end: date
    volume: Decimal | None
    reason: str | None = None

    @property
    def days(self) -> int:
        return (self.end - self.start).days

    @property
    def litres_per_day(self) -> Decimal | None:
        if self.volume is None or self.days <= 0:
            return None
        return self.volume * Decimal(1000) / Decimal(self.days)


def usage_intervals(readings: Iterable[Reading]) -> tuple[UsageInterval, ...]:
    """Only measured differences. Never bridge resets or ambiguous same-day readings."""
    ordered = sorted(readings, key=lambda reading: reading.day)
    ambiguous_days = {a.day for a, b in zip(ordered, ordered[1:]) if a.day == b.day}
    result = []
    for previous, current in zip(ordered, ordered[1:]):
        if previous.day in ambiguous_days or current.day in ambiguous_days:
            reason = "ambiguous_date"
        elif current.marks_meter_change:
            reason = "meter_change"
        elif previous.status.casefold().startswith(("demontaż", "demontaz")):
            reason = "meter_removed"
        elif current.value < previous.value:
            reason = "counter_decrease"
        else:
            reason = None
        result.append(UsageInterval(previous.day, current.day,
                                    None if reason else current.value - previous.value,
                                    reason))
    return tuple(result)


def invoice_total(invoices: Iterable[Invoice], start: date, end: date) -> Decimal:
    if start > end:
        raise DataError("Niepoprawny zakres dat")
    return sum((item.gross for item in invoices if start <= item.issued <= end), ZERO)


def payment_total(payments: Iterable[Payment], start: date, end: date) -> Decimal:
    if start > end:
        raise DataError("Niepoprawny zakres dat")
    return sum((item.amount for item in payments if start <= item.booked <= end), ZERO)


def next_due(documents: Iterable[Outstanding]) -> Outstanding | None:
    return min((item for item in documents if item.remaining > ZERO),
               key=lambda item: (item.due, item.number), default=None)
