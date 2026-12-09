"""Cart pricing."""

from dataclasses import dataclass
from decimal import Decimal

HUNDRED = Decimal(100)


@dataclass(frozen=True)
class CartLine:
    price: Decimal
    qty: int

    @property
    def amount(self) -> Decimal:
        return self.price * self.qty


def cart_subtotal(lines: list[CartLine]) -> Decimal:
    """Sum of line amounts."""
    return sum((line.amount for line in lines), Decimal("0"))


def cart_total(lines: list[CartLine], coupon_pct: int = 0) -> Decimal:
    """Subtotal minus a percentage coupon."""
    subtotal = cart_subtotal(lines)
    return subtotal - subtotal * Decimal(coupon_pct) / HUNDRED
