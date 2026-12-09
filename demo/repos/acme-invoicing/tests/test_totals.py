from decimal import Decimal

import pytest

from invoicing.totals import bulk_discount_pct, invoice_total, line_total


def test_no_discount_below_threshold():
    assert bulk_discount_pct(9) == 0


def test_discount_at_threshold():
    assert bulk_discount_pct(10) == 10


def test_discount_above_threshold():
    assert bulk_discount_pct(25) == 10


def test_rejects_non_positive_quantity():
    with pytest.raises(ValueError):
        bulk_discount_pct(0)


def test_line_total_without_discount():
    assert line_total(3, Decimal("2.50")) == Decimal("7.50")


def test_invoice_total_with_tax():
    assert invoice_total([(1, Decimal("100.00")), (2, Decimal("5.00"))], Decimal("0.20")) == Decimal("132.00")
