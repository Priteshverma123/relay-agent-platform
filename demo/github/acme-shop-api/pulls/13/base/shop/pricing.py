"""Cart pricing."""

from decimal import Decimal


def cart_subtotal(items):
    total = Decimal("0")
    for item in items:
        total = total + item["price"] * item["qty"]
    return total


def cart_total(items, coupon_pct):
    subtotal = cart_subtotal(items)
    discount = subtotal * Decimal(coupon_pct) / Decimal(100)
    return subtotal - discount
