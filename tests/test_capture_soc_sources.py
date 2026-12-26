"""Offline controls for official source acquisition and lossless XLSX cells."""

import io
import zipfile

import pytest

from tools import capture_soc_sources as capture

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


def workbook(extra: dict[str, str] | None = None) -> bytes:
    """Build a small explicitly synthetic OOXML source."""
    content = {
        "xl/workbook.xml": (
            f'<workbook xmlns="{NS}" xmlns:r="{REL}"><sheets>'
            '<sheet name="Population" sheetId="1" r:id="rId1"/>'
            "</sheets></workbook>"
        ),
        "xl/_rels/workbook.xml.rels": (
            f'<Relationships xmlns="{PKG}">'
            '<Relationship Id="rId1" '
            'Target="/xl/worksheets/sheet1.xml" '
            f'Type="{REL}/worksheet"/></Relationships>'
        ),
        "xl/sharedStrings.xml": (
            f'<sst xmlns="{NS}"><si><t>Area</t></si><si><r><t>'
            "Median </t></r><r><t>income</t></r></si></sst>"
        ),
        "xl/worksheets/sheet1.xml": (
            f'<worksheet xmlns="{NS}"><sheetData><row r="1">'
            '<c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c>'
            '</row><row r="2"><c r="A2" t="inlineStr"><is><t>TEST</t>'
            '</is></c><c r="B2"><v>123.50</v></c>'
            '<c r="C2" t="inlineStr"><is><t>..</t></is></c><c r="D2">'
            "<f>SUM(B2)</f><v>123.50</v></c></row></sheetData>"
            "</worksheet>"
        ),
    }
    content.update(extra or {})
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in content.items():
            archive.writestr(name, value)
    return out.getvalue()


def test_preserves_all_cell_types_and_source_coordinates() -> None:
    """Preserve formulas, raw decimal precision and the original cell addresses."""
    result = capture.workbook_cells(workbook())
    cells = {c[0]: c for c in result[0]["cells"]}
    assert result[0]["name"] == "Population"
    assert cells["B1"][2] == "Median income"
    assert cells["B2"][2] == "123.50"
    assert cells["C2"][2] == ".."
    assert cells["D2"][3] == "SUM(B2)"


def test_rejects_html_error_body() -> None:
    """Reject HTML error pages served as workbooks."""
    with pytest.raises(ValueError, match="not an XLSX ZIP"):
        capture.workbook_cells(b"<html>denied</html>")


def test_rejects_archive_traversal() -> None:
    """Reject archive traversal."""
    with pytest.raises(ValueError, match="unsafe workbook component"):
        capture.workbook_cells(workbook({"../outside": "bad"}))


def test_rejects_dtd() -> None:
    """Reject XML document type declarations."""
    with pytest.raises(ValueError, match="DTD/entity content prohibited"):
        capture.workbook_cells(
            workbook({"xl/sharedStrings.xml": '<!DOCTYPE x [<!ENTITY y "hi">]><sst/>'})
        )


def test_rejects_external_links() -> None:
    """Reject external links."""
    with pytest.raises(ValueError, match="unsafe workbook component"):
        capture.workbook_cells(workbook({"xl/externalLinks/externalLink1.xml": "<x/>"}))


def test_rejects_macros() -> None:
    """Reject macros."""
    with pytest.raises(ValueError, match="unsafe workbook component"):
        capture.workbook_cells(workbook({"xl/vbaProject.bin": "bad"}))


def test_rejects_expanded_size_limit() -> None:
    """Limit the expanded size of a workbook."""
    with pytest.raises(ValueError, match="archive limits"):
        capture.workbook_cells(workbook(), max_expanded=1)


def test_rejects_duplicate_coordinate() -> None:
    """Reject repeated cell coordinates."""
    xml = (
        f'<worksheet xmlns="{NS}"><sheetData><row><c r="A1"><v>1</v>'
        '</c><c r="A1"><v>2</v></c></row></sheetData></worksheet>'
    )
    with pytest.raises(ValueError, match="invalid or duplicate cell coordinate"):
        capture.workbook_cells(workbook({"xl/worksheets/sheet1.xml": xml}))


def test_rejects_unknown_shared_string() -> None:
    """Reject references to missing shared strings."""
    xml = (
        f'<worksheet xmlns="{NS}"><sheetData><row><c r="A1" t="s">'
        "<v>99</v></c></row></sheetData></worksheet>"
    )
    with pytest.raises(ValueError, match="invalid shared string reference"):
        capture.workbook_cells(workbook({"xl/worksheets/sheet1.xml": xml}))


def test_only_registered_https_hosts() -> None:
    """Restrict acquisition to registered HTTPS hosts."""
    assert (
        capture.validate_url("https://www3.parliament.nz/media/x.xlsx").hostname
        == "www3.parliament.nz"
    )
    for url in [
        "http://www3.parliament.nz/x",
        "https://evil.example/x",
        "https://@www3.parliament.nz/x",
        "https://a:b@www3.parliament.nz/x",
        "https://www3.parliament.nz:444/x",
        "https://www3.parliament.nz/x?token=secret",
    ]:
        with pytest.raises(ValueError, match="URL outside official source policy"):
            capture.validate_url(url)


def test_source_register_has_both_systems_and_boundary_vintages() -> None:
    """Require both election systems and the expected boundary years."""
    register = capture.SOURCES
    census = [s for s in register if s["family"] == "census"]
    assert len(census) == 4
    assert {(s["system"], s["boundary"]) for s in census} == {
        ("general_electorate", "2020"),
        ("general_electorate", "2025"),
        ("maori_electorate", "2020"),
        ("maori_electorate", "2025"),
    }
    assert all(s["reference_year"] == 2023 for s in census)


def test_missing_sheet_inventory_fails_cleanly() -> None:
    """Report a malformed workbook before processing any cell data."""
    with pytest.raises(ValueError, match="missing workbook sheets"):
        capture.workbook_cells(workbook({"xl/workbook.xml": "<workbook/>"}))
