"""Payment reminders (Mahnwesen) for overdue invoices.

Every overdue or partly paid invoice gets a reminder level based on how late it is,
and a ready-to-send letter in German or English:

    1 - 14 days late   Zahlungserinnerung / Payment reminder      (friendly)
    15 - 30 days late  1. Mahnung        / First reminder         (firmer)
    over 30 days late  2. Mahnung        / Final reminder         (+ late-payment fee)

The fee defaults to the 40 EUR lump sum that § 288 (5) BGB allows between businesses.
It can be changed or switched off with --late-fee; check your company's own policy.
"""
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

LEVELS = [  # (max days overdue, level, German name, English name, days to pay)
    (14, 1, "Zahlungserinnerung", "Payment reminder", 10),
    (30, 2, "1. Mahnung", "First reminder", 10),
    (10**6, 3, "2. Mahnung", "Final reminder", 7),
]


def level_for(days_overdue: int) -> tuple:
    for max_days, level, de, en, pay_days in LEVELS:
        if days_overdue <= max_days:
            return level, de, en, pay_days
    raise ValueError(days_overdue)


def eur(amount: float, lang: str) -> str:
    s = f"{amount:,.2f}"
    return (s.replace(",", "X").replace(".", ",").replace("X", ".") + " €") if lang == "de" else f"€{s}"


def fmt_date(d, lang: str) -> str:
    d = pd.Timestamp(d)
    return d.strftime("%d.%m.%Y") if lang == "de" else d.strftime("%d %B %Y")


TEXT = {
    "de": {
        1: ("sicher ist es im Tagesgeschäft untergegangen: Für unsere Rechnung {id} vom {issue} über {amount}, "
            "fällig am {due}, konnten wir bisher keinen vollständigen Zahlungseingang feststellen.",
            "Wir bitten Sie, den offenen Betrag von {open} bis zum {deadline} unter Angabe der "
            "Rechnungsnummer {id} zu überweisen."),
        2: ("trotz Fälligkeit am {due} ist unsere Rechnung {id} vom {issue} über {amount} weiterhin "
            "nicht vollständig beglichen. Offen ist noch ein Betrag von {open}.",
            "Bitte überweisen Sie diesen Betrag bis spätestens {deadline} unter Angabe der Rechnungsnummer {id}."),
        3: ("für unsere Rechnung {id} vom {issue} über {amount} konnten wir bis heute keinen vollständigen "
            "Zahlungseingang feststellen, obwohl die Zahlung bereits seit dem {due} fällig ist.",
            "Wir fordern Sie auf, den offenen Betrag von {open}{fee_text} – insgesamt {total} – bis spätestens "
            "{deadline} zu überweisen. Andernfalls behalten wir uns weitere Schritte vor."),
        "fee": " zuzüglich der Verzugspauschale von {fee} gemäß § 288 Abs. 5 BGB",
        "greeting": "Sehr geehrte Damen und Herren,",
        "void": "Sollten Sie die Zahlung bereits veranlasst haben, betrachten Sie dieses Schreiben bitte als gegenstandslos.",
        "closing": "Mit freundlichen Grüßen",
        "subject": "{name} – Rechnung {id}",
        "date": "{today}",
    },
    "en": {
        1: ("this is a friendly reminder that we have not yet received full payment for invoice {id} "
            "dated {issue} for {amount}, which was due on {due}.",
            "Please transfer the outstanding amount of {open} by {deadline}, quoting invoice number {id}."),
        2: ("invoice {id} dated {issue} for {amount} was due on {due} and is still not fully paid. "
            "The outstanding amount is {open}.",
            "Please transfer this amount by {deadline} at the latest, quoting invoice number {id}."),
        3: ("we have still not received full payment for invoice {id} dated {issue} for {amount}, "
            "although payment has been due since {due}.",
            "Please transfer the outstanding amount of {open}{fee_text}, a total of {total}, by {deadline} "
            "at the latest. Otherwise we reserve the right to take further steps."),
        "fee": " plus the late-payment fee of {fee} under § 288 (5) German Civil Code (BGB)",
        "greeting": "Dear Sir or Madam,",
        "void": "If you have already made the payment, please disregard this letter.",
        "closing": "Kind regards",
        "subject": "{name} – invoice {id}",
        "date": "{today}",
    },
}


def build_reminders(status: pd.DataFrame, as_of: date, lang: str = "de",
                    company: str = "Accounts Receivable", late_fee: float = 40.0) -> pd.DataFrame:
    """One row per invoice that needs a reminder, including the letter text."""
    due_now = status[(status["days_overdue"] > 0) & (status["open_eur"] > 0)]
    t = TEXT[lang]
    rows = []
    for _, r in due_now.sort_values("days_overdue", ascending=False).iterrows():
        level, name_de, name_en, pay_days = level_for(int(r["days_overdue"]))
        name = name_de if lang == "de" else name_en
        fee = late_fee if level == 3 else 0.0
        deadline = as_of + timedelta(days=pay_days)
        values = {
            "id": r["invoice_id"], "issue": fmt_date(r["issue_date"], lang), "due": fmt_date(r["due_date"], lang),
            "amount": eur(r["amount_eur"], lang), "open": eur(r["open_eur"], lang),
            "deadline": fmt_date(deadline, lang), "total": eur(r["open_eur"] + fee, lang),
            "fee_text": t["fee"].format(fee=eur(fee, lang)) if fee else "",
        }
        first, second = (p.format(**values) for p in t[level])
        letter = "\n".join([
            company, "", r["customer"], "", t["date"].format(today=fmt_date(as_of, lang)), "",
            t["subject"].format(name=name, id=r["invoice_id"]), "", t["greeting"], "",
            first[0].upper() + first[1:] if lang == "en" else first, "", second, "", t["void"], "",
            t["closing"], company,
        ])
        rows.append({
            "invoice_id": r["invoice_id"], "customer": r["customer"], "days_overdue": int(r["days_overdue"]),
            "level": level, "reminder": name, "open_eur": r["open_eur"], "fee_eur": fee,
            "total_due_eur": round(r["open_eur"] + fee, 2), "pay_by": deadline, "letter": letter,
        })
    return pd.DataFrame(rows, columns=["invoice_id", "customer", "days_overdue", "level", "reminder",
                                       "open_eur", "fee_eur", "total_due_eur", "pay_by", "letter"])


def write_letters(reminders: pd.DataFrame, folder: str) -> int:
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.txt"):
        old.unlink()
    for _, r in reminders.iterrows():
        (out / f"{r['invoice_id']}_level{r['level']}.txt").write_text(r["letter"] + "\n", encoding="utf-8")
    return len(reminders)
