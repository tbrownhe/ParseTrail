"""Deterministic text decoding for selected structured originals."""

from __future__ import annotations

import re


def source_encoding(source: bytes, suffix: str) -> str:
    if not source or len(source) > 16 * 1024 * 1024:
        raise ValueError("source_size")
    if suffix == ".csv":
        return "utf-8-sig"
    if suffix not in {".ofx", ".qfx"}:
        raise ValueError("unsupported_source_kind")
    prefix = source[:16384]
    if b"\x00" in prefix or source.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ValueError("unsupported_encoding")
    if prefix.lstrip(b"\xef\xbb\xbf\r\n \t").startswith(b"<?xml"):
        encoding = re.search(rb"<\?xml[^?]*encoding=[\'\"]([^\'\"]+)[\'\"]", prefix)
        if encoding and encoding[1].lower() not in {b"utf-8", b"us-ascii"}:
            raise ValueError("unsupported_encoding")
        if encoding and encoding[1].lower() == b"us-ascii":
            if source.startswith(b"\xef\xbb\xbf"):
                raise ValueError("encoding_conflict")
            return "ascii"
        return "utf-8-sig"
    headers = dict(re.findall(rb"(?m)^([A-Z]+):([^\r\n]*)", prefix.split(b"<", 1)[0]))
    encoding, charset = headers.get(b"ENCODING", b"USASCII"), headers.get(b"CHARSET", b"NONE")
    if encoding == b"USASCII" and charset in {b"1252", b"CP1252"}:
        if source.startswith(b"\xef\xbb\xbf"):
            raise ValueError("encoding_conflict")
        return "cp1252"
    if encoding in {b"UTF-8", b"UTF8", b"UNICODE"} and charset in {b"NONE", b"UTF-8", b"65001"}:
        return "utf-8-sig"
    if encoding == b"USASCII" and charset == b"NONE":
        return "ascii"
    raise ValueError("unsupported_encoding")


def decode_original_text(source: bytes, suffix: str) -> str:
    return source.decode(source_encoding(source, suffix), errors="strict")


def original_byte_selection(source: bytes, suffix: str, start: int, end: int) -> tuple[int, int]:
    """Return Qt UTF-16 cursor offsets, refusing spans within encoded characters."""
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(source):
        raise ValueError("invalid_original_byte_span")
    encoding = source_encoding(source, suffix)
    return tuple(
        len(source[:offset].decode(encoding).replace("\r\n", "\n").replace("\r", "\n").encode("utf-16-le")) // 2
        for offset in (start, end)
    )
