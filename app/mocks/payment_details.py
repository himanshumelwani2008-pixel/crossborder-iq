"""TEMPORARY MOCK DATA: invented money details for the three mock payments.

Real values will come from the invoice and supplier records (Data team) and
Backend A's ``total_rupee_outlay``.
"""

from decimal import Decimal

PAYMENT_DETAILS = {
    1: {"reference": "MOCK-REF-1", "supplier_name": "Mock Supplier One GmbH",
        "expected_debit_inr": Decimal("100000.00")},
    2: {"reference": "MOCK-REF-2", "supplier_name": "Mock Supplier Two Inc",
        "expected_debit_inr": Decimal("250000.00")},
    3: {"reference": "MOCK-REF-3", "supplier_name": "Mock Supplier Three Ltd",
        "expected_debit_inr": Decimal("75000.00")},
}
