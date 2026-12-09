"""Entirely fictitious local structured exports; no confidential source values."""

import csv
import io
import json


def definition(suffix=".ofx", operation="ofx_statement_file_v1"):
    return json.dumps(
        {
            "schema_version": 1,
            "parser_id": "synthetic_structured" + suffix.replace(".", "_"),
            "revision": "1",
            "suffix": suffix,
            "operation": operation,
        },
        separators=(",", ":"),
    ).encode()


def bank_source(*, xml=False, amount="-12.3400", currency="USD", records=1, correction=False):
    def scalar(name, value):
        return f"<{name}>{value}" + (f"</{name}>" if xml else "\n")

    transaction = (
        "<STMTTRN>"
        + scalar("TRNTYPE", "DEBIT")
        + scalar("DTPOSTED", "20261201120000.000[-8:PST]")
        + scalar("TRNAMT", amount)
        + scalar("FITID", "fictional-event-1")
        + scalar("NAME", "Fictional merchant")
    )
    if correction:
        transaction += scalar("CORRECTFITID", "fictional-old-event") + scalar("CORRECTACTION", "REPLACE")
    transaction += "</STMTTRN>"
    root = (
        "<OFX><SIGNONMSGSRSV1><SONRS><FI>"
        + scalar("ORG", "Fictional institution")
        + scalar("FID", "90001")
        + "</FI>"
        + scalar("SESSCOOKIE", "SYNTHETIC_SECRET_MUST_NOT_DISTILL")
        + "</SONRS></SIGNONMSGSRSV1><BANKMSGSRSV1><STMTTRNRS><STMTRS>"
    )
    if currency is not None:
        root += scalar("CURDEF", currency)
    root += (
        "<BANKACCTFROM>"
        + scalar("BANKID", "900000001")
        + scalar("ACCTID", "FAKE-ACCOUNT-A")
        + scalar("ACCTTYPE", "CHECKING")
        + "</BANKACCTFROM><BANKTRANLIST>"
        + scalar("DTSTART", "20261101000000")
        + scalar("DTEND", "20261202000000")
        + transaction * records
        + "</BANKTRANLIST><LEDGERBAL>"
        + scalar("BALAMT", "100000.00")
        + scalar("DTASOF", "20261202000000")
        + "</LEDGERBAL></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"
    )
    prefix = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<?OFX OFXHEADER="200" VERSION="220" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>\n'
        if xml
        else "OFXHEADER:100\nDATA:OFXSGML\nVERSION:102\nSECURITY:NONE\nENCODING:USASCII\nCHARSET:1252\nCOMPRESSION:NONE\n\n"
    )
    return (prefix + root).encode()


def investment_source():
    return (
        bank_source(xml=True)
        .replace(b"BANKMSGSRSV1", b"INVSTMTMSGSRSV1")
        .replace(b"STMTTRNRS", b"INVSTMTTRNRS")
        .replace(b"STMTRS", b"INVSTMTRS")
        .replace(b"BANKACCTFROM", b"INVACCTFROM")
        .replace(b"BANKTRANLIST", b"INVTRANLIST")
        .replace(b"<STMTTRN>", b"<BUYMF><INVBUY><INVTRAN>")
        .replace(
            b"</STMTTRN>",
            b"</INVTRAN><UNITS>2.000001</UNITS><UNITPRICE>6.169996915</UNITPRICE><TOTAL>-12.34</TOTAL></INVBUY></BUYMF>",
        )
        .replace(b"<TRNAMT>-12.3400</TRNAMT>", b"")
        .replace(b"<DTPOSTED>", b"<DTTRADE>")
        .replace(b"</DTPOSTED>", b"</DTTRADE>")
    )


def investment_position_source():
    source = investment_source()
    start = source.index(b"<INVTRANLIST>")
    end = source.index(b"</INVTRANLIST>") + len(b"</INVTRANLIST>")
    return (
        source[:start] + b"<INVPOSLIST><POSMF><INVPOS><SECID><UNIQUEID>FICTIONAL-FUND</UNIQUEID>"
        b"<UNIQUEIDTYPE>OTHER</UNIQUEIDTYPE></SECID><UNITS>2.000001</UNITS>"
        b"<UNITPRICE>50.25</UNITPRICE><MKTVAL>100000.00</MKTVAL>"
        b"</INVPOS></POSMF></INVPOSLIST>" + source[end:]
    )


def csv_source(header, rows):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(header)
    writer.writerows(rows)
    return output.getvalue().encode()
