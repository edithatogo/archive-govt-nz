"""Verify the exact election release served by Hugging Face Static Spaces."""

import argparse
from hashlib import sha256
from pathlib import Path

# Static Spaces adds a variables script after <head> and four metadata tags
# before </head>. Pin the observed bytes at both joins, never discard arbitrary
# scripts or metadata. Re-check host changes against the published source.
_SCRIPT = (101, "5a32b78191e19e9b13ecde81cb9608e5f494e200f52e831d1f4b2b5959ff93d2")
_METADATA = (496, "a4307b4e2e04e5c0887ef8b8aa8094c00eb707c8eecef9e22b980f521d488ccb")


def matches_page(expected: bytes, served: bytes) -> bool:
    """Require every source byte and either both known additions or neither."""
    if served == expected:
        return True
    opening = expected.find(b"<head>")
    closing = expected.find(b"</head>")
    if opening < 0 or closing <= opening:
        return False
    # The first '<' of the injected metadata is shared with the closing tag
    # in the byte comparison, so its measured fragment starts after that '<'.
    for offset, (size, digest) in (
        (opening + len(b"<head>"), _SCRIPT),
        (closing + 1, _METADATA),
    ):
        if sha256(served[offset : offset + size]).hexdigest() != digest:
            return False
        served = served[:offset] + served[offset + size :]
    return served == expected


def main() -> None:
    """Compare local and downloaded assets, including strict binary JSON equality."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("served", type=Path)
    args = parser.parse_args()
    expected = args.source.read_bytes()
    served = args.served.read_bytes()
    if args.source.name == "index.html":
        if matches_page(expected, served):
            return
    elif expected == served:
        return
    message = f"Different published bytes for {args.source.name}"
    raise SystemExit(message)


if __name__ == "__main__":
    main()
