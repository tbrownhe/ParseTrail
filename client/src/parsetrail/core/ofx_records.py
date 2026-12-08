"""Bounded nonvalidating local OFX grammar. No DTD, entity engine or I/O."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from parsetrail.core.structured_text import source_encoding

MAX_NODES = 200_000
MAX_DEPTH = 32
_TOKEN = re.compile(rb"<[^>]{1,1024}>")
_TAG = re.compile(rb"<(/?)([A-Z][A-Z0-9_.-]{0,79})(/?)>")
_SCALARS = frozenset(
    "ACCTID ACCTTYPE BANKID BRANCHID BROKERID CURDEF FID ORG FITID CORRECTFITID CORRECTACTION REVERSALFITID TRNTYPE TRNAMT DTPOSTED DTUSER DTSTART DTEND DTASOF DTTRADE DTSETTLE DTPRICEASOF NAME MEMO TOTAL UNITS UNITPRICE COMMISSION FEES LOAD TAXES SECNAME TICKER UNIQUEID UNIQUEIDTYPE SUBACCTSEC SUBACCTFUND BUYTYPE SELLTYPE TFERACTION POSTYPE INCOMETYPE CASHBAL AVAILCASH MARGINBAL SHORTBAL BUYPOWER MKTVAL CURSYM CURRATE RATE CODE SEVERITY MESSAGE LANGUAGE DTSERVER DTPROFUP SESSCOOKIE INTU.BID INTU.USERID TRNUID INV401KSOURCE CURRENTVESTPCT EMPLOYERNAME PRETAX AFTERTAX MATCH PROFITSHARING ROLLOVER OTHERVEST OTHERNONVEST".split()
)


@dataclass
class OFXNode:
    name: str
    start: int
    value_start: int
    end: int = 0
    value_end: int = 0
    value: str = ""
    raw_value: str = ""
    children: list = field(default_factory=list)


def _unescape(value):
    def replace(match):
        token = match.group(1)
        named = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}
        if token in named:
            return named[token]
        try:
            number = int(token[2:], 16) if token.startswith("#x") else int(token[1:]) if token.startswith("#") else -1
            if number not in {9, 10, 13} and not (
                32 <= number <= 0xD7FF or 0xE000 <= number <= 0xFFFD or 0x10000 <= number <= 0x10FFFF
            ):
                raise ValueError
            return chr(number)
        except (ValueError, OverflowError):
            raise ValueError("unsupported_entity") from None

    # Unknown, unterminated and nested entity syntax is refused, never expanded.
    if "&" in re.sub(r"&([^&;]{1,32});", "", value):
        raise ValueError("malformed_entity")
    return re.sub(r"&([^&;]{1,32});", replace, value)


def parse_ofx(source: bytes, suffix: str):
    encoding = source_encoding(source, suffix)
    source.decode(encoding, errors="strict")
    if b"<!" in source or b"\x00" in source:
        raise ValueError("ofx_declaration_forbidden")
    root_match = re.search(rb"<OFX>", source[:16384])
    if root_match is None:
        raise ValueError("ofx_header")
    prefix = source[: root_match.start()].lstrip(b"\xef\xbb\xbf\r\n \t")
    xml = prefix.startswith(b"<?xml")
    if xml:
        if re.fullmatch(rb"(?:<\?(?:xml|OFX) [^?<>]{1,1024}\?>\s*)+", prefix) is None:
            raise ValueError("ofx_xml_header")
        if not re.search(rb"VERSION=[\'\"]2[0-9]{2}[\'\"]", prefix):
            raise ValueError("ofx_version")
        ofx_header = re.search(rb"<\?OFX ([^?<>]+)\?>", prefix)
        if ofx_header is None:
            raise ValueError("ofx_xml_header")
        attributes = re.findall(rb"([A-Z]+)=[\'\"]([^\'\"]*)[\'\"]", ofx_header[1])
        header = dict(attributes)
        if (
            len(header) != len(attributes)
            or header.get(b"OFXHEADER") != b"200"
            or header.get(b"SECURITY") != b"NONE"
            or header.get(b"COMPRESSION", b"NONE") != b"NONE"
        ):
            raise ValueError("unsupported_ofx_envelope")
    else:
        pairs = re.findall(rb"(?m)^([A-Z]+):([^\r\n]*)", prefix)
        headers = dict(pairs)
        if any(line.strip() and not re.fullmatch(rb"[A-Z]+:[^\r\n]*", line) for line in prefix.splitlines()):
            raise ValueError("ofx_sgml_header")
        if (
            len(headers) != len(pairs)
            or headers.get(b"OFXHEADER") != b"100"
            or headers.get(b"DATA") != b"OFXSGML"
            or not re.fullmatch(rb"1[0-9]{2}", headers.get(b"VERSION", b""))
        ):
            raise ValueError("ofx_sgml_header")
        if headers.get(b"COMPRESSION", b"NONE") != b"NONE" or headers.get(b"SECURITY", b"NONE") != b"NONE":
            raise ValueError("unsupported_ofx_envelope")
    stack, roots = [], []
    previous, count = root_match.start(), 0
    for token in _TOKEN.finditer(source, root_match.start()):
        gap = source[previous : token.start()]
        if b"<" in gap or b">" in gap:
            raise ValueError("ofx_syntax")
        if gap.strip():
            if not stack or stack[-1].children or stack[-1].value:
                raise ValueError("ofx_mixed_content")
            if len(gap) > 16384:
                raise ValueError("ofx_field_limit")
            left, right = len(gap) - len(gap.lstrip()), len(gap.rstrip())
            stack[-1].value_start = previous + left
            stack[-1].value_end = previous + right
            stack[-1].raw_value = gap[left:right].decode(encoding)
            stack[-1].value = _unescape(stack[-1].raw_value)
            if len(stack[-1].value) > 4096:
                raise ValueError("ofx_field_limit")
        match = _TAG.fullmatch(token[0])
        if match is None:
            raise ValueError("ofx_tag_syntax")
        closing, name, empty = match.groups()
        name = name.decode("ascii")
        if (
            stack
            and not xml
            and not stack[-1].children
            and (stack[-1].value or stack[-1].name in _SCALARS)
            and (not closing or stack[-1].name != name)
        ):
            stack.pop().end = token.start()
        if closing:
            if empty or not stack or stack[-1].name != name:
                raise ValueError("ofx_unbalanced")
            stack.pop().end = token.end()
        else:
            count += 1
            if count > MAX_NODES or len(stack) >= MAX_DEPTH or (roots and not stack):
                raise ValueError("ofx_structure_limit")
            node = OFXNode(name, token.start(), token.end(), value_end=token.end())
            if stack:
                stack[-1].children.append(node)
            else:
                roots.append(node)
            if empty:
                node.end = token.end()
            else:
                stack.append(node)
        previous = token.end()
    if stack or len(roots) != 1 or source[previous:].strip():
        raise ValueError("ofx_truncated")
    return roots[0]


def leaves(node, path=""):
    path += "/" + node.name
    if not node.children:
        yield path, node
    for child in node.children:
        yield from leaves(child, path)
