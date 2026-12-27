# Invoice & Payment Reconciliation

A Python tool for German accounts receivable. It reads the bank statement **directly in CAMT.053 format** (the XML statement German banks export and DATEV imports), matches incoming payments to open invoices, writes an Excel report for the finance team and prepares **payment reminders (Mahnungen)** for every overdue invoice – in German or English.

The report shows what is **paid**, **partially paid**, **overpaid**, **paid twice**, **overdue**, and which payments **need a manual check**.

In accounts receivable this check is often done by hand, line by line, in Excel. Real bank references are messy: they contain typos, miss the invoice number, or come from a slightly different company name. This tool handles those cases with clear, explainable rules, and leaves only the real exceptions for a person to review.

## Result on the sample data

500 invoices, 398 bank transactions. All data is synthetic: the customers are fictional example companies (*Muster*, *Beispiel*, *Demo* = "example") and no real customer or bank data is used.

| | |
|---|---|
| Payments matched automatically | **390 of 398 (98.0 %)** |
| – by exact invoice number | 311 |
| – by invoice number with a typo | 28 |
| – by payer name + exact amount (no reference) | 51 |
| Unmatched payments (correctly left for review) | 8 |
| Overdue invoices found | 85 (727,811.62 €) |
| Partial, over- and duplicate payments flagged | 26 / 12 / 27 |
| Reminder letters prepared | 110 (34 reminders, 12 first and 64 final Mahnungen) |

The CSV and the CAMT.053 version of the bank statement give exactly the same result.

## The Excel report

`output/reconciliation_report.xlsx` has four sheets:

- **Summary** – key figures built with live Excel formulas (`SUM`, `SUMIFS`, `COUNTIF`), so they update if someone corrects the data in Excel.
- **Invoices** – every invoice with amount received, open amount, number of payments, status and days overdue. Rows are colour-coded by status.
- **Payments** – every bank transaction with the invoice it was matched to and *how* it was matched, so every decision can be checked.
- **Needs review** – a to-do list: overdue invoices (send a reminder), partial payments, overpayments, duplicates (refund or credit note) and unknown payments.
- **Reminders** – which reminder level each overdue customer gets, the fee, the total to collect and the new payment deadline.

All sheets have frozen headers, filters, € and date formats.

## Matching rules

Applied to every payment, in this order:

1. **Exact reference** – the bank reference contains the invoice number (spaces, dashes and upper/lower case are ignored).
2. **Corrected reference** – the reference has a small typo (≥ 90 % similar to an invoice number) **and** the amount is exactly the invoice amount. If a typo happens to produce another real invoice number, the amount decides which invoice is meant.
3. **Payer + amount** – no usable reference, but the payer is the customer (legal forms like GmbH/AG and umlauts are normalised, e.g. *DEMO FOERDERTECHNIK* = *Demo Fördertechnik GmbH*) and the amount matches one of their open invoices exactly. The oldest open invoice is used first.
4. Otherwise the payment is **unmatched** and goes to the review list. The tool never guesses when the amount does not fit.

## Bank statements in CAMT.053

German banks offer the account statement as **CAMT.053** (ISO 20022 XML), which replaced the old MT940 format. `camt053.py` reads it directly:

- only incoming payments (`CdtDbtInd = CRDT`) in EUR are used – outgoing payments are skipped
- payer name, booking date, bank reference and the remittance text (`RmtInf/Ustrd`) are extracted
- works with older and newer versions of the standard (camt.053.001.02 to .08), because the debtor name moved into a `<Pty>` element in later versions

## Payment reminders (Mahnwesen)

For every invoice that is overdue or only partly paid, `reminders.py` picks a level by how late the payment is and writes a ready-to-send letter to `output/reminders/` (one `.txt` per invoice):

| Days overdue | Level | German | English | Pay within |
|---|---|---|---|---|
| 1 – 14 | 1 | Zahlungserinnerung | Payment reminder | 10 days |
| 15 – 30 | 2 | 1. Mahnung | First reminder | 10 days |
| over 30 | 3 | 2. Mahnung | Final reminder | 7 days |

Final reminders add the **40 € lump sum that § 288 (5) BGB allows between businesses**. The fee can be changed or switched off (`--late-fee 0`) – a company's own dunning policy always decides. Amounts and dates follow German formatting in German letters (`9.260,06 €`, `07.01.2027`).

Example (level 3, German):

```
2. Mahnung – Rechnung INV-2026-0003

Sehr geehrte Damen und Herren,

für unsere Rechnung INV-2026-0003 vom 25.08.2026 über 9.220,06 € konnten wir bis heute keinen
vollständigen Zahlungseingang feststellen, obwohl die Zahlung bereits seit dem 24.09.2026 fällig ist.

Wir fordern Sie auf, den offenen Betrag von 9.220,06 € zuzüglich der Verzugspauschale von 40,00 €
gemäß § 288 Abs. 5 BGB – insgesamt 9.260,06 € – bis spätestens 07.01.2027 zu überweisen. ...
```

The level is based on how many days the payment is late. In real use a company would also record which reminders were already sent, so that nobody receives a final reminder as their first letter.

## How to run

```bash
pip install -r requirements.txt

# 1. create the sample data (or use your own CSV files in the same format)
python generate_sample_data.py --invoices 500 --seed 42

# 2. reconcile, write the Excel report and the reminder letters
python reconcile.py --invoices data/invoices.csv --bank data/bank_statement.camt053.xml \
    --as-of 2026-12-31 --company "Majumder Accounting Services" --lang de

#    the bank statement can also be a CSV:  --bank data/bank_statement.csv
#    English letters:  --lang en      no late fee:  --late-fee 0

# 3. run the tests
python -m unittest discover tests
```

### Input format

`invoices.csv`: `invoice_id, customer, issue_date, due_date, amount_eur`
`bank_statement.csv`: `transaction_id, booking_date, payer, amount_eur, reference` – or a CAMT.053 `.xml` file

## Built with

Python, pandas, openpyxl (Excel formatting, formulas and conditional formatting), xml.etree (CAMT.053), difflib (fuzzy matching), unittest (13 tests).

## Project structure

```
generate_sample_data.py   realistic test data: typos, missing references, partial,
                          over- and duplicate payments, unknown payments;
                          bank statement as CSV and as CAMT.053 XML
reconcile.py              matching, status logic and Excel report
camt053.py                read and write CAMT.053 bank statements
reminders.py              reminder levels and letters (German / English)
tests/                    unit tests for matching, statuses, CAMT.053 and reminders
data/, output/            created when you run the two scripts (seed 42 reproduces
                          the numbers above exactly)
```

## Author

**Abir Majumder** – M.Sc. Web Engineering, Technische Universität Chemnitz  
[LinkedIn](https://www.linkedin.com/in/abir-majumder-633591213/) · [GitHub](https://github.com/AbirMajumder25)

## License

MIT – see [LICENSE](LICENSE).
