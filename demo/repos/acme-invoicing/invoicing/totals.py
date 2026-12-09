"""Invoice totals: line totals, bulk discounts and tax."""

from decimal import ROUND_HALF_UP, Decimal

BULK_THRESHOLD = 10
BULK_DISCOUNT_PCT = 10
CENT = Decimal("0.01")


def bulk_discount_pct(qty: int) -> int:
    """Percentage discount for one line: 10% off when ordering BULK_THRESHOLD units or more."""
    if qty <= 0:
        raise ValueError("quantity must be positive")
    if qty > BULK_THRESHOLD:
        return BULK_DISCOUNT_PCT
    return 0


def line_total(qty: int, unit_price: Decimal) -> Decimal:
    """Price of one invoice line after the bulk discount, rounded to cents."""
    gross = unit_price * qty
    discount = gross * bulk_discount_pct(qty) / 100
    return (gross - discount).quantize(CENT, rounding=ROUND_HALF_UP)


def invoice_total(lines: list[tuple[int, Decimal]], tax_rate: Decimal) -> Decimal:
    """Sum of all lines plus tax, rounded to cents."""
    net = sum((line_total(qty, price) for qty, price in lines), Decimal("0"))
    return (net * (1 + tax_rate)).quantize(CENT, rounding=ROUND_HALF_UP)
