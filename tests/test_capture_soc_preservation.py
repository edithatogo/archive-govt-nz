"""Prove extraction failure cannot discard an acquired official original."""

from __future__ import annotations

from hashlib import sha256
from typing import TYPE_CHECKING
from unittest.mock import patch

from tests.test_capture_soc_sources import workbook

from tools import capture_soc_sources as capture

if TYPE_CHECKING:
    from pathlib import Path


def test_original_survives_extraction_failure(tmp_path: Path) -> None:
    """Keep the original and its exact digest if the workbook cannot be extracted."""
    raw = workbook({"xl/externalLinks/externalLink1.xml": "<x/>"})
    output = tmp_path / "capture"
    with (
        patch.object(capture, "SOURCES", [capture.SOURCES[0]]),
        patch.object(capture, "download", return_value=(raw, {})),
    ):
        result = capture.capture(output)
    assert (output / "census2023_general_2020.xlsx").read_bytes() == raw
    record = result["records"][0]
    assert record["status"] == "captured_extraction_failed"
    assert record["sha256"] == sha256(raw).hexdigest()
