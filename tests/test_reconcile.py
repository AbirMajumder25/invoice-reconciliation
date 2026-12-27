"""Tests for the matching rules. Run with:  python -m unittest discover tests"""
import sys
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reconcile import invoice_status, match_payments, norm_name  # noqa: E402


def frames(invoices, payments):
    inv = pd.DataFrame(invoices, columns=["invoice_id", "customer", "issue_date", "due_date", "amount_eur"])
    inv["issue_date"] = pd.to_datetime(inv["issue_date"])
    inv["due_date"] = pd.to_datetime(inv["due_date"])
    bank = pd.DataFrame(payments, columns=["transaction_id", "booking_date", "payer", "amount_eur", "reference"])
    bank["booking_date"] = pd.to_datetime(bank["booking_date"])
    return inv, bank


INVOICES = [
    ["INV-2026-0001", "Elbtal Maschinenbau GmbH", "2026-09-01", "2026-10-01", 1000.00],
    ["INV-2026-0002", "Nordlicht Logistik AG", "2026-09-01", "2026-10-01", 2500.00],
    ["INV-2026-0003", "Dresdner Fördertechnik GmbH", "2026-09-01", "2026-10-01", 780.50],
    ["INV-2026-0004", "Riesa Stahlbau KG", "2026-12-01", "2027-01-31", 400.00],
]


class MatchingRules(unittest.TestCase):
    def run_case(self, payments):
        inv, bank = frames(INVOICES, payments)
        return match_payments(inv, bank)

    def test_exact_reference(self):
        out = self.run_case([["T1", "2026-10-01", "Elbtal", 1000.00, "Rechnung INV-2026-0001"]])
        self.assertEqual(out.loc[0, "invoice_id"], "INV-2026-0001")
        self.assertEqual(out.loc[0, "match_method"], "Exact reference")

    def test_reference_with_typo(self):
        out = self.run_case([["T1", "2026-10-01", "Nordlicht", 2500.00, "RE INV-2026-002"]])
        self.assertEqual(out.loc[0, "invoice_id"], "INV-2026-0002")
        self.assertEqual(out.loc[0, "match_method"], "Corrected reference")

    def test_typo_with_wrong_amount_is_not_guessed(self):
        out = self.run_case([["T1", "2026-10-01", "Somebody", 99.00, "RE INV-2026-002"]])
        self.assertEqual(out.loc[0, "match_method"], "Unmatched")

    def test_payer_and_amount_without_reference(self):
        out = self.run_case([["T1", "2026-10-01", "DRESDNER FOERDERTECHNIK", 780.50, "Zahlung"]])
        self.assertEqual(out.loc[0, "invoice_id"], "INV-2026-0003")
        self.assertEqual(out.loc[0, "match_method"], "Payer + amount")

    def test_unknown_payment_stays_unmatched(self):
        out = self.run_case([["T1", "2026-10-01", "M. Schulz", 123.45, ""]])
        self.assertEqual(out.loc[0, "match_method"], "Unmatched")

    def test_umlauts_are_normalised(self):
        self.assertEqual(norm_name("Dresdner Fördertechnik GmbH"), norm_name("DRESDNER FOERDERTECHNIK"))


class Statuses(unittest.TestCase):
    def statuses(self, payments, as_of=date(2026, 12, 31)):
        inv, bank = frames(INVOICES, payments)
        st = invoice_status(inv, match_payments(inv, bank), as_of)
        return dict(zip(st["invoice_id"], st["status"]))

    def test_all_statuses(self):
        s = self.statuses([
            ["T1", "2026-10-01", "Elbtal", 1000.00, "INV-2026-0001"],      # paid
            ["T2", "2026-10-01", "Nordlicht", 1000.00, "INV-2026-0002"],   # partial
            ["T3", "2026-10-01", "Elbtal", 1000.00, "INV-2026-0001"],      # 0001 paid twice
        ])
        self.assertEqual(s["INV-2026-0001"], "Duplicate payment")
        self.assertEqual(s["INV-2026-0002"], "Partially paid")
        self.assertEqual(s["INV-2026-0003"], "Overdue")   # due 01.10., nothing received
        self.assertEqual(s["INV-2026-0004"], "Open")      # not due until 2027

    def test_overpaid(self):
        s = self.statuses([["T1", "2026-10-01", "Elbtal", 1010.00, "INV-2026-0001"]])
        self.assertEqual(s["INV-2026-0001"], "Overpaid")


if __name__ == "__main__":
    unittest.main()
