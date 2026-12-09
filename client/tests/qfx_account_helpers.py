"""Fictional retirement evidence, independent of the owner's private exports."""

from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from parsetrail.core.data_catalog import key_id_for_public_key
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.structured_import import parse_structured
from parsetrail.core.workspace import Workspace
from scripts.catalog_release import signed_catalog_bytes

from .scoped_preferences_helpers import isolated_preferences


def source():
    def transaction(kind, body, identifier):
        inner = (
            f"<INVTRAN><FITID>fictional-{identifier}</FITID><DTTRADE>20250728000000</DTTRADE>"
            "<DTSETTLE>20250729000000</DTSETTLE></INVTRAN>"
            "<SECID><UNIQUEID>FICTIONAL-FUND</UNIQUEID><UNIQUEIDTYPE>OTHER</UNIQUEIDTYPE></SECID>" + body
        )
        if kind == "BUYMF":
            inner = "<INVBUY>" + inner + "</INVBUY><BUYTYPE>BUY</BUYTYPE>"
        return f"<{kind}>{inner}</{kind}>"

    records = (
        transaction(
            "TRANSFER",
            "<UNITS>12.345</UNITS><UNITPRICE>100.00</UNITPRICE><TFERACTION>OUT</TFERACTION>"
            "<POSTYPE>LONG</POSTYPE><INV401KSOURCE>PRETAX</INV401KSOURCE>",
            "transfer",
        )
        + transaction("BUYMF", "<UNITS>2</UNITS><UNITPRICE>100</UNITPRICE><TOTAL>200</TOTAL>", "purchase")
        + transaction("INVEXPENSE", "<TOTAL>-2.50</TOTAL>", "expense")
        + transaction(
            "REINVEST",
            "<INCOMETYPE>DIV</INCOMETYPE><UNITS>0.05</UNITS><UNITPRICE>100</UNITPRICE><TOTAL>5</TOTAL>",
            "reinvestment",
        )
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<?OFX OFXHEADER="200" VERSION="220" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>'
        "<OFX><INVSTMTMSGSRSV1><INVSTMTTRNRS><INVSTMTRS><DTASOF>20261207000000</DTASOF><CURDEF>USD</CURDEF>"
        "<INVACCTFROM><BROKERID>fictional.invalid</BROKERID><ACCTID>FAKE-RETIREMENT</ACCTID></INVACCTFROM>"
        "<INVTRANLIST><DTSTART>20250701000000</DTSTART><DTEND>20250801000000</DTEND>"
        + records
        + "</INVTRANLIST><INVPOSLIST></INVPOSLIST><INV401KBAL><PRETAX>0</PRETAX><TOTAL>0.00</TOTAL>"
        "</INV401KBAL></INVSTMTRS></INVSTMTTRNRS></INVSTMTMSGSRSV1></OFX>"
    ).encode()


def make_workspace(root, *, imported=True):
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    workspace = Workspace.create(
        root / "profile.db",
        root / "catalog",
        trusted_keys={key_id_for_public_key(public): public},
        preferences_paths=isolated_preferences(root / "preferences.json"),
    )
    definitions = Path(__file__).parents[2] / "devtools/parser_engine_pilot/structured_definitions"
    snapshot, signature, _ = signed_catalog_bytes(definitions, private, release_sequence=1, source_revision="a" * 40)
    workspace.catalog_cache.activate(snapshot, signature)
    declaration = (definitions / "qfx_local_file-definition.json").read_bytes()
    content = source()
    evidence = parse_structured(declaration, content, suffix=".qfx")
    with ProfileStore.open(workspace.profile_path) as store:
        store.add_financial_account(
            FinancialAccount("retirement", "Fictional Retirement", "asset", None, product_type="investment")
        )
        if imported:
            store.import_source(content, declaration, evidence, suffix=".qfx")
            store.bind_source_account(evidence.source_sha256, "FAKE-RETIREMENT", "full", "retirement")
    return workspace
