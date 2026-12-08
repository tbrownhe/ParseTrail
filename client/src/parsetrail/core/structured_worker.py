"""Fixed structured-source worker entry. Input/output contain private data."""

from __future__ import annotations

import sys


def main(args=None):
    from parsetrail.core.worker_limits import enforce_child_memory_limit

    args = sys.argv[1:] if args is None else args
    try:
        if len(args) != 1:
            return 2
        enforce_child_memory_limit(args[0])
        # Parent attaches the Windows memory job before releasing stdin.
        raw = sys.stdin.buffer.read(17 * 1024 * 1024 + 1)
        if not raw or len(raw) > 17 * 1024 * 1024:
            return 2
        from parsetrail.core.structured_import import parse_structured

        definition_size = int.from_bytes(raw[:4], "big")
        suffix_size = raw[4]
        if not 0 < definition_size <= 65536 or not 0 < suffix_size <= 5:
            return 2
        boundary = 5 + definition_size
        result = parse_structured(
            raw[5:boundary],
            raw[boundary + suffix_size :],
            suffix=raw[boundary : boundary + suffix_size].decode("ascii"),
        )
        output = result.model_dump_json().encode("utf-8")
        if len(output) > 32 * 1024 * 1024:
            return 2
        sys.stdout.buffer.write(output)
        return 0
    except Exception:
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
