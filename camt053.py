"""Read and write bank statements in the CAMT.053 format (ISO 20022).

CAMT.053 is the XML account statement that German banks provide for download
and that accounting software such as DATEV imports. Only incoming payments
(credit entries, CdtDbtInd = CRDT) are relevant for receivables, so only those
are returned.
"""
import xml.etree.ElementTree as ET
from datetime import date

import pandas as pd

NS = "urn:iso:std:iso:20022:tech:xsd:camt.053.001.08"


def _local(tag: str) -> str:
    """'{urn:iso:...}Ntry' -> 'Ntry' so any camt.053 version (.02 to .08) works."""
    return tag.rsplit("}", 1)[-1]


def _find(el, path: str):
    """Namespace-agnostic find: _find(entry, 'BookgDt/Dt')."""
    for part in path.split("/"):
        if el is None:
            return None
        el = next((c for c in el if _local(c.tag) == part), None)
    return el


def _text(el, path: str, default: str = "") -> str:
    node = _find(el, path)
    return node.text.strip() if node is not None and node.text else default


def read_camt053(path: str) -> pd.DataFrame:
    """Return incoming payments as transaction_id, booking_date, payer, amount_eur, reference."""
    root = ET.parse(path).getroot()
    rows = []
    for el in root.iter():
        if _local(el.tag) != "Ntry":
            continue
        if _text(el, "CdtDbtInd") != "CRDT":
            continue
        tx = _find(el, "NtryDtls/TxDtls")
        amount_el = _find(el, "Amt")
        if amount_el is not None and amount_el.get("Ccy", "EUR") != "EUR":
            continue
        # debtor name moved into <Pty> in newer camt versions - accept both
        payer = _text(tx, "RltdPties/Dbtr/Pty/Nm") or _text(tx, "RltdPties/Dbtr/Nm")
        rmt = _find(tx, "RmtInf")
        reference = "" if rmt is None else " ".join(
            u.text.strip() for u in rmt if _local(u.tag) == "Ustrd" and u.text
        )
        rows.append({
            "transaction_id": _text(el, "AcctSvcrRef") or _text(tx, "Refs/AcctSvcrRef") or _text(tx, "Refs/EndToEndId"),
            "booking_date": _text(el, "BookgDt/Dt") or _text(el, "BookgDt/DtTm")[:10],
            "payer": payer,
            "amount_eur": float(_text(el, "Amt", "0")),
            "reference": reference,
        })
    df = pd.DataFrame(rows, columns=["transaction_id", "booking_date", "payer", "amount_eur", "reference"])
    df["booking_date"] = pd.to_datetime(df["booking_date"])
    return df


def write_camt053(payments: list[list], path: str, iban: str = "DE89370400440532013000") -> None:
    """Write [transaction_id, booking_date, payer, amount, reference] rows as a camt.053 statement."""
    ET.register_namespace("", NS)
    q = lambda t: f"{{{NS}}}{t}"  # noqa: E731
    doc = ET.Element(q("Document"))
    stmt_root = ET.SubElement(doc, q("BkToCstmrStmt"))
    hdr = ET.SubElement(stmt_root, q("GrpHdr"))
    ET.SubElement(hdr, q("MsgId")).text = "SAMPLE-STATEMENT-2026"
    ET.SubElement(hdr, q("CreDtTm")).text = f"{date(2026, 12, 31).isoformat()}T18:00:00"
    stmt = ET.SubElement(stmt_root, q("Stmt"))
    ET.SubElement(stmt, q("Id")).text = "STMT-2026-H2"
    acct = ET.SubElement(ET.SubElement(stmt, q("Acct")), q("Id"))
    ET.SubElement(acct, q("IBAN")).text = iban

    for tx_id, booked, payer, amount, reference in payments:
        ntry = ET.SubElement(stmt, q("Ntry"))
        amt = ET.SubElement(ntry, q("Amt"), Ccy="EUR")
        amt.text = f"{float(amount):.2f}"
        ET.SubElement(ntry, q("CdtDbtInd")).text = "CRDT"
        ET.SubElement(ET.SubElement(ntry, q("Sts")), q("Cd")).text = "BOOK"
        ET.SubElement(ET.SubElement(ntry, q("BookgDt")), q("Dt")).text = booked
        ET.SubElement(ET.SubElement(ntry, q("ValDt")), q("Dt")).text = booked
        ET.SubElement(ntry, q("AcctSvcrRef")).text = tx_id
        txd = ET.SubElement(ET.SubElement(ntry, q("NtryDtls")), q("TxDtls"))
        ET.SubElement(ET.SubElement(txd, q("Refs")), q("EndToEndId")).text = "NOTPROVIDED"
        dbtr = ET.SubElement(ET.SubElement(ET.SubElement(txd, q("RltdPties")), q("Dbtr")), q("Pty"))
        ET.SubElement(dbtr, q("Nm")).text = payer
        if reference:
            ET.SubElement(ET.SubElement(txd, q("RmtInf")), q("Ustrd")).text = reference

    ET.indent(doc)
    ET.ElementTree(doc).write(path, encoding="utf-8", xml_declaration=True)
