# Invoice & Payment Reconciliation

A Python tool that matches incoming bank payments to open invoices and produces an Excel report for the finance team: what is **paid**, **partially paid**, **overpaid**, **paid twice**, **overdue**, and which payments **need a manual check**.

In accounts receivable this check is often done by hand, line by line, in Excel. Real bank references are messy: they contain typos, miss the invoice number, or come from a slightly different company name. This tool handles those cases with clear, explainable rules, and leaves only the real exceptions for a person to review.

## Result on the sample data

500 invoices, 398 bank transactions (all data is made up):

| | |
|---|---|
| Payments matched automatically | **390 of 398 (98.0 %)** |
| – by exact invoice number | 311 |
| – by invoice number with a typo | 28 |
| – by payer name + exact amount (no reference) | 51 |
| Unmatched payments (correctly left for review) | 8 |
| Overdue invoices found | 85 (727,811.62 €) |
| Partial, over- and duplicate payments flagged | 26 / 12 / 27 |

## The Excel report

`output/reconciliation_report.xlsx` has four sheets:

- **Summary** – key figures built with live Excel formulas (`SUM`, `SUMIFS`, `COUNTIF`), so they update if someone corrects the data in Excel.
- **Invoices** – every invoice with amount received, open amount, number of payments, status and days overdue. Rows are colour-coded by status.
- **Payments** – every bank transaction with the invoice it was matched to and *how* it was matched, so every decision can be checked.
- **Needs review** – a to-do list: overdue invoices (send a reminder), partial payments, overpayments, duplicates (refund or credit note) and unknown payments.

All sheets have frozen headers, filters, € and date formats.

## Matching rules

Applied to every payment, in this order:

1. **Exact reference** – the bank reference contains the invoice number (spaces, dashes and upper/lower case are ignored).
2. **Corrected reference** – the reference has a small typo (≥ 90 % similar to an invoice number) **and** the amount is exactly the invoice amount. If a typo happens to produce another real invoice number, the amount decides which invoice is meant.
3. **Payer + amount** – no usable reference, but the payer is the customer (legal forms like GmbH/AG and umlauts are normalised, e.g. *FOERDERTECHNIK* = *Fördertechnik*) and the amount matches one of their open invoices exactly. The oldest open invoice is used first.
4. Otherwise the payment is **unmatched** and goes to the review list. The tool never guesses when the amount does not fit.

## How to run

```bash
pip install -r requirements.txt

# 1. create the sample data (or use your own CSV files in the same format)
python generate_sample_data.py --invoices 500 --seed 42

# 2. reconcile and write the Excel report
python reconcile.py --invoices data/invoices.csv --bank data/bank_statement.csv \
    --as-of 2026-12-31 --out output/reconciliation_report.xlsx

# 3. run the tests
python -m unittest discover tests
```

### Input format

`invoices.csv`: `invoice_id, customer, issue_date, due_date, amount_eur`
`bank_statement.csv`: `transaction_id, booking_date, payer, amount_eur, reference`

## Built with

Python, pandas, openpyxl (Excel formatting, formulas and conditional formatting), difflib (fuzzy matching), unittest.

## Project structure

```
generate_sample_data.py   realistic test data: typos, missing references, partial,
                          over- and duplicate payments, unknown payments
reconcile.py              matching, status logic and Excel report
tests/                    unit tests for every matching rule and status
data/, output/            created when you run the two scripts (seed 42 reproduces
                          the numbers above exactly)
```
