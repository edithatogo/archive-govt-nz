"""Check static-host insertions without accepting changes to election content."""

from hashlib import sha256
from typing import TYPE_CHECKING

from tools import verify_election_space as space

if TYPE_CHECKING:
    import pytest


def test_static_space_only_accepts_pinned_additions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise both byte joins using small known test fragments."""
    script = b"<script>host()</script>"
    metadata = b'meta name="host"><'
    monkeypatch.setattr(space, "_SCRIPT", (len(script), sha256(script).hexdigest()))
    monkeypatch.setattr(
        space, "_METADATA", (len(metadata), sha256(metadata).hexdigest())
    )
    source = b"<head>title</head>votes"
    hosted = b"<head>" + script + b"title<" + metadata + b"/head>votes"
    assert space.matches_page(source, source)
    assert space.matches_page(source, hosted)
    assert not space.matches_page(source, hosted.replace(b"votes", b"vote!"))
    assert not space.matches_page(source, hosted.replace(b"host", b"else", 1))
    assert not space.matches_page(source, hosted.replace(metadata, b""))
    assert not space.matches_page(source, hosted + script)
    assert not space.matches_page(
        source, hosted.replace(script + b"title", b"title" + script)
    )
    assert not space.matches_page(b"other", hosted)
