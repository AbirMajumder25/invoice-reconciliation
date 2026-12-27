"""Invoice and payment reconciliation.

Matches incoming bank payments to open invoices and writes an Excel report
showing what is paid, partially paid, overpaid, overdue or needs a manual check.

Usage:
    python reconcile.py --invoices data/invoices.csv --bank data/bank_statement.csv \
        --as-of 2026-12-31 --out output/reconciliation_report.xlsx
"""
import argparse
import re
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from camt053 import read_camt053
from reminders import build_reminders, write_letters

TOLERANCE = 0.01          # amounts within 1 cent count as equal
FUZZY_REF_MIN = 0.90      # similarity needed to accept a reference with a typo
FUZZY_NAME_MIN = 0.85     # similarity needed to accept a payer name

LEGAL_FORMS = r"\b(GMBH|AG|KG|UG|SE|CO|PARTNER|HAFTUNGSBESCHRAENKT)\b"


# ---------------------------------------------------------------- helpers
def norm_id(text: str) -> str:
    """'Rechnung inv-2026 0012' -> 'RECHNUNGINV20260012'."""
    return re.sub(r"[^A-Z0-9]", "", str(text).upper())


UMLAUTS = str.maketrans({"Ä": "AE", "Ö": "OE", "Ü": "UE", "ß": "SS"})


def norm_name(text: str) -> str:
    """'Dresdner Fördertechnik GmbH' and 'DRESDNER FOERDERTECHNIK' -> 'DRESDNERFOERDERTECHNIK'."""
    t = str(text).upper().translate(UMLAUTS).replace("&", " ")
    t = re.sub(LEGAL_FORMS, " ", t)
    return re.sub(r"[^A-Z0-9]", "", t)


def similar(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def payer_is(payer: str, customer: str) -> bool:
    """Both already normalised with norm_name."""
    return bool(payer) and (payer in customer or similar(payer, customer) >= FUZZY_NAME_MIN)


def same_amount(a: float, b: float) -> bool:
    return abs(a - b) < TOLERANCE


def ref_candidates(reference: str) -> list[str]:
    """Pieces of a bank reference that look like an invoice number."""
    ref = norm_id(reference)
    return re.findall(r"[A-Z]{2,3}\d{6,9}|\d{7,9}", ref)


# ---------------------------------------------------------------- matching
def load(invoices_csv: str, bank_csv: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    inv = pd.read_csv(invoices_csv, parse_dates=["issue_date", "due_date"])
    if str(bank_csv).lower().endswith(".xml"):      # CAMT.053 statement exported from the bank
        bank = read_camt053(bank_csv)
    else:
        bank = pd.read_csv(bank_csv, parse_dates=["booking_date"], keep_default_na=False)
    inv["amount_eur"] = inv["amount_eur"].astype(float)
    bank["amount_eur"] = bank["amount_eur"].astype(float)
    return inv, bank


def match_payments(inv: pd.DataFrame, bank: pd.DataFrame) -> pd.DataFrame:
    """Return the bank statement with 'invoice_id' and 'match_method' columns.

    Rules, applied in this order for every payment:
      1. Exact reference  - the reference contains the invoice number.
      2. Corrected reference - the reference has a small typo (>= 90 % similar)
         and the amount is exactly the invoice amount.
      3. Payer + amount  - no usable reference, but the payer is the customer and the
         amount matches one of their open invoices exactly.
      Anything else is left unmatched for a manual check.
    """
    ids = dict(zip(inv["invoice_id"].map(norm_id), inv["invoice_id"]))
    amount = dict(zip(inv["invoice_id"], inv["amount_eur"]))
    customer = dict(zip(inv["invoice_id"], inv["customer"].map(norm_name)))
    due = dict(zip(inv["invoice_id"], inv["due_date"]))
    received: dict[str, float] = {i: 0.0 for i in inv["invoice_id"]}

    invoice_col, method_col = [], []
    for _, p in bank.iterrows():
        cands = ref_candidates(p["reference"])
        hit, method = None, None

        # 1. exact reference
        exact = [ids[c] for c in cands if c in ids]
        if exact:
            hit, method = exact[0], "Exact reference"
            # a swapped digit can point to a *different* real invoice:
            # if another very similar open invoice of the same customer fits the amount exactly, use that one
            if not same_amount(p["amount_eur"], amount[hit]):
                payer = norm_name(p["payer"])
                for c in cands:
                    for nid, iid in ids.items():
                        if iid != hit and similar(c, nid) >= FUZZY_REF_MIN \
                                and same_amount(p["amount_eur"], amount[iid]) and received[iid] == 0 \
                                and payer_is(payer, customer[iid]):
                            hit, method = iid, "Corrected reference"
                            break

        # 2. reference with a typo
        if hit is None and cands:
            best, score = None, 0.0
            for c in cands:
                for nid, iid in ids.items():
                    s = similar(c, nid)
                    if s > score:
                        best, score = iid, s
            if best and score >= FUZZY_REF_MIN and same_amount(p["amount_eur"], amount[best]):
                hit, method = best, "Corrected reference"

        # 3. payer + exact amount among the customer's open invoices
        if hit is None:
            payer = norm_name(p["payer"])
            options = [
                iid for iid in amount
                if received[iid] == 0
                and same_amount(p["amount_eur"], amount[iid])
                and payer_is(payer, customer[iid])
            ]
            if options:
                hit = min(options, key=lambda i: due[i])   # oldest open invoice first
                method = "Payer + amount"

        if hit is not None:
            received[hit] += p["amount_eur"]
        invoice_col.append(hit)
        method_col.append(method or "Unmatched")

    out = bank.copy()
    out["invoice_id"] = invoice_col
    out["match_method"] = method_col
    return out


def invoice_status(inv: pd.DataFrame, payments: pd.DataFrame, as_of: date) -> pd.DataFrame:
    matched = payments.dropna(subset=["invoice_id"])
    agg = matched.groupby("invoice_id").agg(
        received_eur=("amount_eur", "sum"),
        payments=("amount_eur", "size"),
        last_payment=("booking_date", "max"),
    )
    out = inv.merge(agg, how="left", left_on="invoice_id", right_index=True)
    out["received_eur"] = out["received_eur"].fillna(0.0).round(2)
    out["payments"] = out["payments"].fillna(0).astype(int)
    out["open_eur"] = (out["amount_eur"] - out["received_eur"]).round(2)

    as_of_ts = pd.Timestamp(as_of)
    statuses, overdue_days = [], []
    for _, r in out.iterrows():
        late = (as_of_ts - r["due_date"]).days
        if r["payments"] >= 2 and same_amount(r["received_eur"], 2 * r["amount_eur"]):
            s = "Duplicate payment"
        elif same_amount(r["received_eur"], r["amount_eur"]):
            s = "Paid"
        elif r["received_eur"] > r["amount_eur"]:
            s = "Overpaid"
        elif r["received_eur"] > 0:
            s = "Partially paid"
        elif late > 0:
            s = "Overdue"
        else:
            s = "Open"
        statuses.append(s)
        overdue_days.append(late if s in ("Overdue", "Partially paid") and late > 0 else 0)
    out["status"] = statuses
    out["days_overdue"] = overdue_days
    return out


# ---------------------------------------------------------------- Excel report
HEADER_FILL = PatternFill("solid", fgColor="1F3864")
HEADER_FONT = Font(bold=True, color="FFFFFF")
STATUS_COLORS = {
    "Paid": "C6EFCE", "Open": "FFFFFF", "Overdue": "FFC7CE", "Partially paid": "FFEB9C",
    "Overpaid": "DDEBF7", "Duplicate payment": "F4B084",
}
EUR = '#,##0.00 "€"'


def write_table(ws, df: pd.DataFrame, money_cols=(), date_cols=()) -> None:
    ws.append(list(df.columns))
    for cell in ws[1]:
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        cell.alignment = Alignment(vertical="center")
    for row in df.itertuples(index=False):
        ws.append([None if (isinstance(v, float) and pd.isna(v)) or v is pd.NaT
                   else (v.date() if isinstance(v, pd.Timestamp) else v) for v in row])
    for idx, col in enumerate(df.columns, start=1):
        letter = get_column_letter(idx)
        width = max(len(str(col)), *(len(str(v)) for v in df[col].head(200))) + 2
        ws.column_dimensions[letter].width = min(width, 45)
        if col in money_cols:
            for c in ws[letter][1:]:
                c.number_format = EUR
        if col in date_cols:
            for c in ws[letter][1:]:
                c.number_format = "DD.MM.YYYY"
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


def build_report(status: pd.DataFrame, payments: pd.DataFrame, as_of: date, path: str,
                 reminders: pd.DataFrame | None = None) -> None:
    wb = Workbook()

    # Invoices sheet
    ws_inv = wb.active
    ws_inv.title = "Invoices"
    cols = ["invoice_id", "customer", "issue_date", "due_date", "amount_eur",
            "received_eur", "open_eur", "payments", "last_payment", "status", "days_overdue"]
    write_table(ws_inv, status[cols], money_cols={"amount_eur", "received_eur", "open_eur"},
                date_cols={"issue_date", "due_date", "last_payment"})
    status_col = get_column_letter(cols.index("status") + 1)
    rng = f"A2:{get_column_letter(len(cols))}{len(status) + 1}"
    for name, color in STATUS_COLORS.items():
        if color != "FFFFFF":
            ws_inv.conditional_formatting.add(
                rng, FormulaRule(formula=[f'${status_col}2="{name}"'], fill=PatternFill("solid", fgColor=color)))

    # Payments sheet
    ws_pay = wb.create_sheet("Payments")
    pcols = ["transaction_id", "booking_date", "payer", "amount_eur", "reference", "invoice_id", "match_method"]
    write_table(ws_pay, payments[pcols], money_cols={"amount_eur"}, date_cols={"booking_date"})

    # Needs review sheet: everything a person should look at
    review_inv = status[status["status"].isin(["Overdue", "Partially paid", "Overpaid", "Duplicate payment"])].copy()
    review_inv["issue"] = review_inv["status"].map({
        "Overdue": "Payment missing - send a reminder",
        "Partially paid": "Only part of the amount received",
        "Overpaid": "More received than invoiced - check fees or refund",
        "Duplicate payment": "Invoice paid twice - refund or credit note",
    })
    review_pay = payments[payments["match_method"] == "Unmatched"].copy()
    review = pd.concat([
        pd.DataFrame({
            "type": "Invoice", "id": review_inv["invoice_id"], "party": review_inv["customer"],
            "amount_eur": review_inv["open_eur"].abs(), "date": review_inv["due_date"], "issue": review_inv["issue"],
        }),
        pd.DataFrame({
            "type": "Payment", "id": review_pay["transaction_id"], "party": review_pay["payer"],
            "amount_eur": review_pay["amount_eur"], "date": review_pay["booking_date"],
            "issue": "Payment matches no invoice - identify payer",
        }),
    ], ignore_index=True)
    ws_rev = wb.create_sheet("Needs review")
    write_table(ws_rev, review, money_cols={"amount_eur"}, date_cols={"date"})

    # Reminders sheet: which letter goes to whom
    if reminders is not None:
        ws_rem = wb.create_sheet("Reminders")
        write_table(ws_rem, reminders.drop(columns=["letter"]),
                    money_cols={"open_eur", "fee_eur", "total_due_eur"}, date_cols={"pay_by"})

    # Summary sheet (live Excel formulas, so it updates if someone edits the data)
    ws = wb.create_sheet("Summary", 0)
    n = len(status) + 1
    amt, rec, opn, st = (f"Invoices!{get_column_letter(cols.index(c) + 1)}2:"
                         f"{get_column_letter(cols.index(c) + 1)}{n}"
                         for c in ("amount_eur", "received_eur", "open_eur", "status"))
    m = len(payments) + 1
    meth = f"Payments!G2:G{m}"
    rows = [
        ("Reconciliation report", None, None),
        ("As of", as_of, "DD.MM.YYYY"),
        (None, None, None),
        ("Invoices", f"=COUNTA({st})", "0"),
        ("Total invoiced", f"=SUM({amt})", EUR),
        ("Total received", f"=SUM({rec})", EUR),
        ("Still open", f'=SUMIFS({opn},{st},"Overdue")+SUMIFS({opn},{st},"Open")+SUMIFS({opn},{st},"Partially paid")', EUR),
        (None, None, None),
        ("Paid", f'=COUNTIF({st},"Paid")', "0"),
        ("Open (not yet due)", f'=COUNTIF({st},"Open")', "0"),
        ("Overdue", f'=COUNTIF({st},"Overdue")', "0"),
        ("Overdue amount", f'=SUMIFS({opn},{st},"Overdue")', EUR),
        ("Partially paid", f'=COUNTIF({st},"Partially paid")', "0"),
        ("Overpaid", f'=COUNTIF({st},"Overpaid")', "0"),
        ("Duplicate payments", f'=COUNTIF({st},"Duplicate payment")', "0"),
        (None, None, None),
        ("Bank transactions", f"=COUNTA({meth})", "0"),
        ("Matched automatically", f'=COUNTA({meth})-COUNTIF({meth},"Unmatched")', "0"),
        ("Match rate", f'=(COUNTA({meth})-COUNTIF({meth},"Unmatched"))/COUNTA({meth})', "0.0%"),
        ("Unmatched payments", f'=COUNTIF({meth},"Unmatched")', "0"),
        ("Items to review", f"=COUNTA('Needs review'!A2:A{len(review) + 1})", "0"),
    ]
    if reminders is not None:
        k = len(reminders) + 1
        rows += [
            (None, None, None),
            ("Reminders to send", f"=COUNTA(Reminders!A2:A{k})", "0"),
            ("– payment reminders", f"=COUNTIF(Reminders!D2:D{k},1)", "0"),
            ("– first reminders", f"=COUNTIF(Reminders!D2:D{k},2)", "0"),
            ("– final reminders", f"=COUNTIF(Reminders!D2:D{k},3)", "0"),
            ("Total to collect", f"=SUM(Reminders!H2:H{k})", EUR),
        ]
    for label, value, fmt in rows:
        ws.append([label, value])
        if fmt:
            ws.cell(ws.max_row, 2).number_format = fmt
    ws["A1"].font = Font(bold=True, size=14)
    for r in (4, 9, 17, 23):
        ws.cell(r, 1).font = Font(bold=True)
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 18

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


# ---------------------------------------------------------------- main
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--invoices", default="data/invoices.csv")
    parser.add_argument("--bank", default="data/bank_statement.csv",
                        help="bank statement as CSV or as CAMT.053 XML (.xml)")
    parser.add_argument("--as-of", default=date.today().isoformat(), help="report date, YYYY-MM-DD")
    parser.add_argument("--out", default="output/reconciliation_report.xlsx")
    parser.add_argument("--letters", default="output/reminders", help="folder for the reminder letters")
    parser.add_argument("--lang", choices=["de", "en"], default="de", help="language of the reminder letters")
    parser.add_argument("--company", default="Muster Engineering GmbH", help="sender name on the letters")
    parser.add_argument("--late-fee", type=float, default=40.0,
                        help="fee added to final reminders (default 40 EUR, § 288 (5) BGB); 0 to switch off")
    args = parser.parse_args()

    as_of = date.fromisoformat(args.as_of)
    inv, bank = load(args.invoices, args.bank)
    payments = match_payments(inv, bank)
    status = invoice_status(inv, payments, as_of)
    reminders = build_reminders(status, as_of, args.lang, args.company, args.late_fee)
    build_report(status, payments, as_of, args.out, reminders)
    letters = write_letters(reminders, args.letters)

    matched = (payments["match_method"] != "Unmatched").sum()
    print(f"Reconciled {len(inv)} invoices against {len(bank)} bank transactions (as of {as_of}).")
    print(f"Matched automatically: {matched}/{len(bank)} ({matched / len(bank):.1%})")
    print(payments["match_method"].value_counts().to_string())
    print()
    print(status["status"].value_counts().to_string())
    print(f"\nOverdue amount: {status.loc[status.status == 'Overdue', 'open_eur'].sum():,.2f} EUR")
    print(f"Reminder letters ({args.lang}): {letters} in {args.letters}/ "
          f"- levels 1/2/3: {', '.join(str((reminders.level == i).sum()) for i in (1, 2, 3))}")
    print(f"Report written to {args.out}")


if __name__ == "__main__":
    main()
