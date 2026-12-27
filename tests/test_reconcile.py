"""Tests for the matching rules. Run with:  python -m unittest discover tests"""
import sys
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from camt053 import read_camt053, write_camt053  # noqa: E402
from reconcile import invoice_status, match_payments, norm_name  # noqa: E402
from reminders import build_reminders, level_for  # noqa: E402


def frames(invoices, payments):
    inv = pd.DataFrame(invoices, columns=["invoice_id", "customer", "issue_date", "due_date", "amount_eur"])
    inv["issue_date"] = pd.to_datetime(inv["issue_date"])
    inv["due_date"] = pd.to_datetime(inv["due_date"])
    bank = pd.DataFrame(payments, columns=["transaction_id", "booking_date", "payer", "amount_eur", "reference"])
    bank["booking_date"] = pd.to_datetime(bank["booking_date"])
    return inv, bank


INVOICES = [
    ["INV-2026-0001", "Muster Maschinenbau GmbH", "2026-09-01", "2026-10-01", 1000.00],
    ["INV-2026-0002", "Beispiel Logistik AG", "2026-09-01", "2026-10-01", 2500.00],
    ["INV-2026-0003", "Demo Fördertechnik GmbH", "2026-09-01", "2026-10-01", 780.50],
    ["INV-2026-0004", "Muster Stahlbau KG", "2026-12-01", "2027-01-31", 400.00],
]


class MatchingRules(unittest.TestCase):
    def run_case(self, payments):
        inv, bank = frames(INVOICES, payments)
        return match_payments(inv, bank)

    def test_exact_reference(self):
        out = self.run_case([["T1", "2026-10-01", "Muster Maschinenbau", 1000.00, "Rechnung INV-2026-0001"]])
        self.assertEqual(out.loc[0, "invoice_id"], "INV-2026-0001")
        self.assertEqual(out.loc[0, "match_method"], "Exact reference")

    def test_reference_with_typo(self):
        out = self.run_case([["T1", "2026-10-01", "Beispiel Logistik", 2500.00, "RE INV-2026-002"]])
        self.assertEqual(out.loc[0, "invoice_id"], "INV-2026-0002")
        self.assertEqual(out.loc[0, "match_method"], "Corrected reference")

    def test_typo_with_wrong_amount_is_not_guessed(self):
        out = self.run_case([["T1", "2026-10-01", "Somebody", 99.00, "RE INV-2026-002"]])
        self.assertEqual(out.loc[0, "match_method"], "Unmatched")

    def test_payer_and_amount_without_reference(self):
        out = self.run_case([["T1", "2026-10-01", "DEMO FOERDERTECHNIK", 780.50, "Zahlung"]])
        self.assertEqual(out.loc[0, "invoice_id"], "INV-2026-0003")
        self.assertEqual(out.loc[0, "match_method"], "Payer + amount")

    def test_unknown_payment_stays_unmatched(self):
        out = self.run_case([["T1", "2026-10-01", "M. Schulz", 123.45, ""]])
        self.assertEqual(out.loc[0, "match_method"], "Unmatched")

    def test_umlauts_are_normalised(self):
        self.assertEqual(norm_name("Demo Fördertechnik GmbH"), norm_name("DEMO FOERDERTECHNIK"))


class Statuses(unittest.TestCase):
    def statuses(self, payments, as_of=date(2026, 12, 31)):
        inv, bank = frames(INVOICES, payments)
        st = invoice_status(inv, match_payments(inv, bank), as_of)
        return dict(zip(st["invoice_id"], st["status"]))

    def test_all_statuses(self):
        s = self.statuses([
            ["T1", "2026-10-01", "Muster Maschinenbau", 1000.00, "INV-2026-0001"],      # paid
            ["T2", "2026-10-01", "Beispiel Logistik", 1000.00, "INV-2026-0002"],   # partial
            ["T3", "2026-10-01", "Muster Maschinenbau", 1000.00, "INV-2026-0001"],      # 0001 paid twice
        ])
        self.assertEqual(s["INV-2026-0001"], "Duplicate payment")
        self.assertEqual(s["INV-2026-0002"], "Partially paid")
        self.assertEqual(s["INV-2026-0003"], "Overdue")   # due 01.10., nothing received
        self.assertEqual(s["INV-2026-0004"], "Open")      # not due until 2027

    def test_overpaid(self):
        s = self.statuses([["T1", "2026-10-01", "Muster Maschinenbau", 1010.00, "INV-2026-0001"]])
        self.assertEqual(s["INV-2026-0001"], "Overpaid")


class Camt053(unittest.TestCase):
    def test_round_trip(self):
        import tempfile
        rows = [["TX-1", "2026-10-01", "Muster Maschinenbau GmbH", "1000.00", "Rechnung INV-2026-0001"],
                ["TX-2", "2026-10-02", "M. Schulz", "12.50", ""]]
        with tempfile.TemporaryDirectory() as d:
            path = f"{d}/statement.xml"
            write_camt053(rows, path)
            df = read_camt053(path)
        self.assertEqual(list(df["transaction_id"]), ["TX-1", "TX-2"])
        self.assertEqual(df.loc[0, "payer"], "Muster Maschinenbau GmbH")
        self.assertAlmostEqual(df.loc[0, "amount_eur"], 1000.00)
        self.assertEqual(df.loc[0, "reference"], "Rechnung INV-2026-0001")
        self.assertEqual(df.loc[1, "reference"], "")

    def test_outgoing_payments_are_ignored(self):
        import tempfile
        xml = ('<?xml version="1.0"?><Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02">'
               "<BkToCstmrStmt><Stmt>"
               '<Ntry><Amt Ccy="EUR">50.00</Amt><CdtDbtInd>DBIT</CdtDbtInd><BookgDt><Dt>2026-10-01</Dt></BookgDt>'
               "<AcctSvcrRef>OUT-1</AcctSvcrRef></Ntry>"
               '<Ntry><Amt Ccy="EUR">75.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><BookgDt><Dt>2026-10-02</Dt></BookgDt>'
               "<AcctSvcrRef>IN-1</AcctSvcrRef><NtryDtls><TxDtls><RltdPties><Dbtr><Nm>Muster Stahlbau</Nm></Dbtr>"
               "</RltdPties><RmtInf><Ustrd>INV-2026-0004</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>"
               "</Stmt></BkToCstmrStmt></Document>")
        with tempfile.TemporaryDirectory() as d:
            path = f"{d}/old_version.xml"
            Path(path).write_text(xml, encoding="utf-8")
            df = read_camt053(path)
        self.assertEqual(list(df["transaction_id"]), ["IN-1"])      # the DBIT entry is skipped
        self.assertEqual(df.loc[0, "payer"], "Muster Stahlbau")      # older camt.053.001.02 layout


class Reminders(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(level_for(1)[0], 1)
        self.assertEqual(level_for(14)[0], 1)
        self.assertEqual(level_for(15)[0], 2)
        self.assertEqual(level_for(30)[0], 2)
        self.assertEqual(level_for(31)[0], 3)

    def test_fee_only_on_final_reminder(self):
        inv, bank = frames(INVOICES, [["T1", "2026-10-01", "Beispiel Logistik", 1000.00, "INV-2026-0002"]])
        st = invoice_status(inv, match_payments(inv, bank), date(2026, 12, 31))
        rem = build_reminders(st, date(2026, 12, 31), "de", "Test GmbH", 40.0)
        self.assertEqual(set(rem["invoice_id"]), {"INV-2026-0001", "INV-2026-0002", "INV-2026-0003"})
        row = rem.set_index("invoice_id").loc["INV-2026-0002"]       # 1500 € still open, 91 days late
        self.assertEqual(row["level"], 3)
        self.assertAlmostEqual(row["total_due_eur"], 1540.00)
        self.assertIn("1.540,00 €", row["letter"])                   # German number format
        self.assertIn("§ 288 Abs. 5 BGB", row["letter"])

    def test_no_fee_when_switched_off(self):
        inv, bank = frames(INVOICES, [])
        st = invoice_status(inv, match_payments(inv, bank), date(2026, 12, 31))
        rem = build_reminders(st, date(2026, 12, 31), "en", "Test GmbH", 0.0)
        self.assertTrue((rem["fee_eur"] == 0).all())
        self.assertNotIn("BGB", " ".join(rem["letter"]))


if __name__ == "__main__":
    unittest.main()
