"""Prove extraction failure cannot discard an acquired official original."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING
from unittest.mock import patch

from tests.test_capture_soc_sources import workbook

from tools import capture_soc_sources as capture

if TYPE_CHECKING:
    from pathlib import Path


def test_original_survives_extraction_failure(tmp_path: Path) -> None:
    """Retain the exact original and its hash for unsupported spreadsheet features."""
    raw = workbook({"xl/externalLinks/externalLink1.xml": "<x/>"})
    output = tmp_path / "capture"
    with (
        patch.object(capture, "SOURCES", [capture.SOURCES[0]]),
        patch.object(capture, "download", return_value=(raw, {})),
    ):
        result = capture.capture(output)
    assert (output / "census2023_general_2020.xlsx").read_bytes() == raw
    assert result["records"][0]["status"] == "captured_extraction_failed"
    assert result["records"][0]["sha256"] == hashlib.sha256(raw).hexdigest()
