"""Generate realistic, made-up invoice and bank statement data for testing.

All companies, amounts and transactions are fictional (Muster/Beispiel/Demo = "example").

Usage:
    python generate_sample_data.py --invoices 500 --seed 42
"""
import argparse
import csv
import random
from datetime import date, timedelta
from pathlib import Path

from camt053 import write_camt053

CUSTOMERS = [
    "Muster Maschinenbau GmbH", "Beispiel Logistik AG", "Demo Engineering GmbH",
    "Muster Anlagentechnik KG", "Beispiel & Partner Consulting", "Muster Metallbau GmbH",
    "Demo Fördertechnik GmbH", "Beispiel Energy Services", "Muster Automation GmbH",
    "Demo Werkzeugbau AG", "Beispiel Components GmbH", "Muster Industrieservice",
    "Demo Materials GmbH", "Beispiel Montage GmbH", "Muster Stahlbau KG",
]


def typo(text: str, rng: random.Random) -> str:
    """Introduce one small typing error, like a real bank reference."""
    if len(text) < 4:
        return text
    i = rng.randrange(1, len(text) - 1)
    kind = rng.choice(["drop", "swap", "space"])
    if kind == "drop":
        return text[:i] + text[i + 1:]
    if kind == "swap":
        return text[:i] + text[i + 1] + text[i] + text[i + 2:]
    return text[:i] + " " + text[i:]


def payer_variant(name: str, rng: random.Random) -> str:
    """Banks often shorten or upper-case the payer name."""
    choice = rng.random()
    if choice < 0.3:
        return name.upper()
    if choice < 0.5:
        return name.replace(" GmbH", "").replace(" AG", "").replace(" KG", "")
    return name


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--invoices", type=int, default=500)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", default="data")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    out = Path(args.out)
    out.mkdir(exist_ok=True)

    start = date(2026, 7, 1)
    invoices, payments = [], []
    tx = 1

    for n in range(1, args.invoices + 1):
        inv_id = f"INV-2026-{n:04d}"
        customer = rng.choice(CUSTOMERS)
        issue = start + timedelta(days=rng.randrange(0, 170))
        due = issue + timedelta(days=rng.choice([14, 30, 30, 30, 60]))
        amount = round(rng.uniform(250, 18000), 2)
        invoices.append([inv_id, customer, issue.isoformat(), due.isoformat(), f"{amount:.2f}"])

        r = rng.random()
        if r < 0.12:          # not paid yet
            continue
        pay_date = due + timedelta(days=rng.randrange(-10, 25))
        if pay_date > date(2026, 12, 31):
            continue
        payer = payer_variant(customer, rng)

        if r < 0.62:          # clean payment with correct reference
            ref, paid = f"Rechnung {inv_id}", amount
        elif r < 0.74:        # reference with a typo
            ref, paid = f"RE {typo(inv_id, rng)}", amount
        elif r < 0.84:        # no usable reference at all
            ref, paid = rng.choice(["Zahlung", "Payment", "Ueberweisung", ""]), amount
        elif r < 0.91:        # partial payment
            ref, paid = f"{inv_id} Teilzahlung", round(amount * rng.choice([0.5, 0.3, 0.8]), 2)
        elif r < 0.95:        # paid slightly too much (e.g. fees, rounding)
            ref, paid = inv_id, round(amount + rng.choice([5, 10, 25.5]), 2)
        else:                 # paid twice by mistake
            ref, paid = f"Rechnung {inv_id}", amount
            payments.append([f"TX-{tx:05d}", pay_date.isoformat(), payer, f"{paid:.2f}", ref])
            tx += 1
            pay_date += timedelta(days=rng.randrange(1, 6))

        payments.append([f"TX-{tx:05d}", pay_date.isoformat(), payer, f"{paid:.2f}", ref])
        tx += 1

    # money that arrived but belongs to no invoice
    for _ in range(max(3, args.invoices // 60)):
        d = date(2026, 8, 1) + timedelta(days=rng.randrange(0, 150))
        payments.append([f"TX-{tx:05d}", d.isoformat(), rng.choice(["Unbekannt", "M. Schulz", "Kautionsrueckzahlung"]),
                         f"{round(rng.uniform(50, 3000), 2):.2f}", rng.choice(["", "Erstattung", "Sonstiges"])])
        tx += 1

    payments.sort(key=lambda p: p[1])

    with open(out / "invoices.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["invoice_id", "customer", "issue_date", "due_date", "amount_eur"])
        w.writerows(invoices)
    with open(out / "bank_statement.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["transaction_id", "booking_date", "payer", "amount_eur", "reference"])
        w.writerows(payments)

    write_camt053(payments, str(out / "bank_statement.camt053.xml"))

    print(f"Wrote {len(invoices)} invoices and {len(payments)} bank transactions to {out}/ "
          f"(bank statement as CSV and as CAMT.053 XML)")


if __name__ == "__main__":
    main()
