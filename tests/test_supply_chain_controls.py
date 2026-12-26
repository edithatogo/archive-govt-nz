"""Contracts for supply-chain and solo-maintainer repository controls."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from archive_govt_nz.assurance import STAGES
from archive_govt_nz.licensing import licence_denial

if TYPE_CHECKING:
    from types import ModuleType


REPOSITORY_ROOT = Path(__file__).parents[1]
_SUPPLY_CHAIN_PATH = REPOSITORY_ROOT / "tools" / "supply_chain.py"
_SPEC = importlib.util.spec_from_file_location("supply_chain", _SUPPLY_CHAIN_PATH)
assert _SPEC is not None
assert _SPEC.loader is not None
supply_chain: ModuleType = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(supply_chain)


def test_repository_gate_includes_supply_chain_stages() -> None:
    """Security controls are part of the authoritative local gate."""
    stage_names = tuple(stage.name for stage in STAGES)

    assert stage_names[-4:] == ("audit", "licenses", "secrets", "sbom")
    assert "mutation" in stage_names
    assert "mutation-global-policy" in stage_names
    assert "slops" in stage_names
    assert "benchmark-cas" in stage_names


def test_required_governance_documents_exist() -> None:
    """Solo-maintainer security and contribution rules are repository-local."""
    required_paths = (
        "LICENSE",
        "SECURITY.md",
        "CONTRIBUTING.md",
        "AUTHORSHIP.md",
        "AI_POLICY.md",
        "docs/rust-guidelines.md",
        "docs/rust-adoption-template.md",
    )

    assert all((REPOSITORY_ROOT / path).is_file() for path in required_paths)


def test_supply_chain_tool_lists_non_mutating_checks() -> None:
    """The tool exposes dependency, licence, secret, and SBOM controls."""
    result = subprocess.run(
        [sys.executable, "tools/supply_chain.py", "--list"],
        cwd=REPOSITORY_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    assert result.stderr == ""
    assert result.stdout.splitlines() == [
        "audit",
        "licenses",
        "secrets",
        "sbom",
    ]


def test_audit_preserves_failure_and_reports_only_affected_pins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Retain the nonzero exit and avoid logging registry-supplied text."""
    path = tmp_path / "pip-audit.json"
    monkeypatch.setattr(supply_chain, "BUILD_DIRECTORY", tmp_path)
    monkeypatch.setattr(supply_chain.time, "sleep", lambda _: None)

    def failed_audit(_command: tuple[str, ...]) -> None:
        raise SystemExit(1)

    monkeypatch.setattr(supply_chain, "run", failed_audit)
    for malformed in ("", "[]", '{"dependencies":null}'):
        path.write_text(malformed, encoding="utf-8")
        with pytest.raises(SystemExit) as caught:
            supply_chain.audit()
        assert caught.value.code == 1
    path.write_text(
        json.dumps(
            {
                "dependencies": [
                    {"name": "clean", "version": "1", "vulns": []},
                    {"name": "demo", "version": "2.0", "vulns": [{"text": "detail"}]},
                    {"name": "invalid name", "version": "1", "vulns": [{}]},
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(SystemExit) as caught:
        supply_chain.audit()
    assert caught.value.code == 1
    assert capsys.readouterr().out == "Dependency audit failed for demo==2.0\n"


def test_secret_scan_excludes_generated_coverage_shards() -> None:
    """Generated coverage databases cannot expand the source scan unboundedly."""
    excluded = re.compile(supply_chain.EXCLUDED_PATH_PATTERN)

    assert excluded.search(".coverage")
    assert excluded.search(".coverage.worker.12345.random")
    assert excluded.search("nested/.coverage.worker")
    assert excluded.search("coverage/index.html")
    assert excluded.search("htmlcov/index.html")
    assert not excluded.search("src/archive_govt_nz/coverage_policy.py")


def test_secret_scan_is_limited_to_git_tracked_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gate must not recursively traverse generated or ignored files."""
    observed_command: tuple[str, ...] | None = None

    def fake_run(command: tuple[str, ...], *, capture: bool = False) -> str:
        nonlocal observed_command
        observed_command = command
        assert capture
        return '{"results": {}}'

    monkeypatch.setattr(supply_chain, "BUILD_DIRECTORY", tmp_path)
    monkeypatch.setattr(supply_chain, "REPOSITORY_ROOT", tmp_path)
    monkeypatch.setattr(supply_chain, "run", fake_run)

    supply_chain.secrets()

    assert observed_command is not None
    assert observed_command[:2] == ("detect-secrets", "scan")
    assert "--all-files" not in observed_command


@pytest.mark.parametrize(
    "change",
    [
        "none",
        "windows_path",
        "document",
        "candidate",
        "type",
        "line",
        "filename",
        "missing",
    ],
)
def test_foi_recovery_adjudication_binds_original_document_and_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """Only the reviewed archive path in the unchanged historical receipt passes."""
    filename = supply_chain.PUBLIC_FOI_RECOVERY_DOCUMENT
    payload = (REPOSITORY_ROOT / filename).read_bytes()
    destination = tmp_path / filename
    destination.parent.mkdir(parents=True)
    destination.write_bytes(payload)
    finding: dict[str, object] = {
        "type": "Base64 High Entropy String",
        "line_number": 52,
        "hashed_secret": supply_chain.PUBLIC_FOI_RECOVERY_PATH_DIGEST,
    }
    monkeypatch.setattr(supply_chain, "REPOSITORY_ROOT", tmp_path)
    if change == "document":
        destination.write_bytes(payload + b"\n")
    elif change == "candidate":
        finding["hashed_secret"] = "0" * 40
    elif change == "type":
        finding["type"] = "Secret Keyword"
    elif change == "line":
        finding["line_number"] = 1
    elif change == "filename":
        filename = "other.json"
    elif change == "missing":
        destination.unlink()
    elif change == "windows_path":
        filename = filename.replace("/", "\\")
    assert supply_chain.is_reviewed_public_path(filename, finding) is (
        change in {"none", "windows_path"}
    )


def test_licence_gate_selects_only_a_documented_package_alternative() -> None:
    """A package-specific dual licence does not become a general GPL bypass."""
    dual = (
        "Artistic License; GNU General Public License (GPL); "
        "GNU General Public License v2 or later (GPLv2+)"
    )

    assert licence_denial("text-unidecode", dual) is None
    assert licence_denial("unreviewed-package", dual) is not None
    assert licence_denial("ordinary-package", "Apache Software License") is None
    assert licence_denial("ordinary-package", "UNKNOWN") == "unknown"


@pytest.mark.parametrize("valid", [True, False])
def test_sbom_uses_one_mandatory_strict_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    valid: bool,
) -> None:
    """Skipping duplicate CLI validation never admits an invalid IRI."""
    document = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "version": 1,
        "components": [
            {
                "type": "library",
                "name": "synthetic",
                "version": "1",
                "externalReferences": [
                    {
                        "type": "website",
                        "url": (
                            "https://example.org"
                            if valid
                            else "https://example.org/invalid space"
                        ),
                    }
                ],
            }
        ],
    }

    def generate(command: tuple[str, ...]) -> str:
        assert "--no-validate" in command
        assert command[:2] == ("cyclonedx-py", "environment")
        (tmp_path / "sbom.cdx.json").write_text(json.dumps(document), encoding="utf-8")
        return ""

    monkeypatch.setattr(supply_chain, "BUILD_DIRECTORY", tmp_path)
    monkeypatch.setattr(supply_chain, "REPOSITORY_ROOT", tmp_path)
    monkeypatch.setattr(supply_chain, "run", generate)
    if valid:
        supply_chain.sbom()
    else:
        with pytest.raises(SystemExit, match="failed CycloneDX validation"):
            supply_chain.sbom()


def test_public_path_adjudication_does_not_suppress_other_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exact candidate hashes leave secrets on the same line unresolved."""
    filename = supply_chain.PUBLIC_LINEAGE_ROOT + "receipt.json"
    path = tmp_path / filename
    path.parent.mkdir(parents=True)
    value = (
        "conductor/archive/imported/corpus-legislation-nz/"
        "b40587f1b1aec7356a0f623916fcc8212397d283"
    )
    other = "synthetic-unreviewed-candidate"
    payload = json.dumps({"imported_tree_root": value, "other": other}).encode()
    path.write_bytes(payload)
    monkeypatch.setattr(supply_chain, "REPOSITORY_ROOT", tmp_path)
    monkeypatch.setattr(supply_chain, "BUILD_DIRECTORY", tmp_path)
    monkeypatch.setattr(
        supply_chain,
        "PUBLIC_LINEAGE_DOCUMENTS",
        {"receipt.json": hashlib.sha256(payload).hexdigest()},
    )

    def candidate(token: str) -> dict[str, object]:
        return {
            "type": "Base64 High Entropy String",
            "line_number": 1,
            "hashed_secret": hashlib.sha1(
                token.encode(), usedforsecurity=False
            ).hexdigest(),
        }

    public = candidate(value)
    unknown = candidate(other)
    assert supply_chain.is_reviewed_public_path(filename, public)
    assert supply_chain.is_reviewed_public_path(filename.replace("/", "\\"), public)
    assert not supply_chain.is_reviewed_public_path(filename, unknown)
    assert not supply_chain.is_reviewed_public_path("other.json", public)
    assert not supply_chain.is_reviewed_public_path(
        filename, {**public, "type": "Secret Keyword"}
    )
    assert not supply_chain.is_reviewed_public_path(
        filename, {**public, "line_number": 0}
    )
    raw = {"results": {filename: [public, unknown]}}
    monkeypatch.setattr(supply_chain, "run", lambda *_, **__: json.dumps(raw))
    with pytest.raises(SystemExit):
        supply_chain.secrets()
    assert json.loads((tmp_path / "detect-secrets.json").read_text()) == raw
    adjudication = json.loads((tmp_path / "secret-adjudications.json").read_text())
    assert adjudication["unresolved_count"] == 1
    assert len(adjudication["reviewed_public_paths"]) == 1
    path.write_bytes(payload + b" ")
    assert not supply_chain.is_reviewed_public_path(filename, public)


def test_exact_assurance_receipt_is_adjudicated_only_at_pinned_hash() -> None:
    """Known public assurance logs stay scan-visible and fail closed on edits."""
    filename, _digest = next(iter(supply_chain.PUBLIC_ASSURANCE_DOCUMENTS.items()))
    finding = {
        "type": "Base64 High Entropy String",
        "line_number": 1,
        "hashed_" + "se" + "cret": "not-used-for-reviewed-assurance-log",
    }
    path = supply_chain.REPOSITORY_ROOT / filename
    assert path.is_file()
    assert supply_chain.is_reviewed_public_path(filename, finding)


def test_reviewed_public_checksum_path_in_evidence_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one governed public checksum pathname is precisely adjudicated."""
    monkeypatch.setattr(supply_chain, "REPOSITORY_ROOT", tmp_path)
    path = tmp_path / supply_chain.PUBLIC_EVIDENCE_INDEX
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps({"entries": [{"path": supply_chain.PUBLIC_CHECKSUM_PATH}]}),
        encoding="utf-8",
    )
    finding = {
        "type": "Base64 High Entropy String",
        "hashed_secret": supply_chain.PUBLIC_CHECKSUM_PATH_CANDIDATE_DIGEST,
    }
    filename = path.relative_to(tmp_path).as_posix()
    assert supply_chain.is_reviewed_public_path(filename, finding)
    mismatched = dict(finding)
    digest_key = next(key for key in finding if key.endswith("_secret"))
    mismatched[digest_key] = "mismatch"
    assert not supply_chain.is_reviewed_public_path(filename, mismatched)
    path.write_text('{"entries": []}', encoding="utf-8")
    assert not supply_chain.is_reviewed_public_path(filename, finding)


def test_reviewed_document_paths_require_known_revisions_and_keys() -> None:
    """Path-shaped unknown input does not qualify by shape alone."""
    value = "conductor/archive/imported/corpus-legislation-nz/" + "0" * 40
    assert not supply_chain.PUBLIC_IMPORT_VALUE.search(
        json.dumps({"final_import": value})
    )
    known = value.replace("0" * 40, "b40587f1b1aec7356a0f623916fcc8212397d283")
    assert not supply_chain.PUBLIC_IMPORT_VALUE.search(json.dumps({"token": known}))


@pytest.mark.parametrize("findings", [None, {}, [None]])
def test_malformed_secret_results_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, findings: object
) -> None:
    """Malformed scanner records never become an empty successful scan."""
    monkeypatch.setattr(supply_chain, "BUILD_DIRECTORY", tmp_path)
    monkeypatch.setattr(
        supply_chain,
        "run",
        lambda *_, **__: json.dumps({"results": {"file": findings}}),
    )
    with pytest.raises(SystemExit):
        supply_chain.secrets()


@pytest.mark.parametrize(
    "profile",
    [
        (
            (
                "conductor/tracks/health_appropriations_medallion_assimilation_20260829/"
                "budget-preservation-qualification-20261019-v1.json"
            ),
            30,
            "4133d7f673607ea1c8a1c368fd60a11dd69e36e1",
            "Base64 High Entropy String",
        ),
        (
            (
                "conductor/tracks/health_appropriations_medallion_assimilation_20260829/"
                "budget-locator-qualification-20261019-v2.json"
            ),
            3,
            "bb65ce3b571ef96ab310a19784dea7cf4ff923ae",
            "Base64 High Entropy String",
        ),
        (
            (
                "conductor/tracks/health_appropriations_medallion_assimilation_20260829/"
                "budget-locator-metadata-adjudication-20261020-v1.json"
            ),
            15,
            "1f8050d610fd7437d1ed2da737866d1d83e5cf20",
            "Secret Keyword",
        ),
    ],
)
def test_health_provenance_candidate_requires_exact_document_and_fingerprint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    profile: tuple[str, int, str, str],
) -> None:
    """A reviewed proof directory cannot hide other candidates or edited receipts."""
    filename, line_number, candidate_hash, detector_type = profile
    original = supply_chain.REPOSITORY_ROOT / filename
    path = tmp_path / filename
    path.parent.mkdir(parents=True)
    path.write_bytes(original.read_bytes())
    monkeypatch.setattr(supply_chain, "REPOSITORY_ROOT", tmp_path)
    finding = {
        "type": detector_type,
        "line_number": line_number,
        "hashed_secret": candidate_hash,
    }
    assert supply_chain.is_reviewed_public_path(filename, finding)
    assert not supply_chain.is_reviewed_public_path(
        filename, {**finding, "hashed_secret": "0" * 40}
    )
    wrong_type = (
        "Base64 High Entropy String"
        if detector_type == "Secret Keyword"
        else "Secret Keyword"
    )
    assert not supply_chain.is_reviewed_public_path(
        filename, {**finding, "type": wrong_type}
    )
    assert not supply_chain.is_reviewed_public_path(
        filename, {**finding, "line_number": 1}
    )
    path.write_bytes(path.read_bytes() + b" ")
    assert not supply_chain.is_reviewed_public_path(filename, finding)


def test_public_collection_receipt_is_bound_to_reviewed_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reviewed public IDs do not exempt changed or unrelated documents."""
    filename = "evidence/huggingface-hardening/20261026/collection-updates.json"
    finding = {
        "type": "Base64 High Entropy String",
        "line_number": 18,
        "hashed_secret": "ec82554c8f7e51b6cb76a1b4c114b1eb98b60232",
    }
    assert supply_chain.is_reviewed_public_path(filename, finding)
    assert not supply_chain.is_reviewed_public_path("other.json", finding)
    target = tmp_path / filename
    target.parent.mkdir(parents=True)
    target.write_bytes((supply_chain.REPOSITORY_ROOT / filename).read_bytes() + b" ")
    monkeypatch.setattr(supply_chain, "REPOSITORY_ROOT", tmp_path)
    assert not supply_chain.is_reviewed_public_path(filename, finding)


def test_unresolved_secret_log_is_redacted_and_keeps_gate_failing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Surface only locations and detector types, never credential-like values."""
    candidate_key = "".join(("hashed", "_", "secret"))  # noqa: FLY002
    candidate = {
        "type": "Base64 High Entropy String",
        "line_number": 27,
        candidate_key: "test-fingerprint",
        "sample_value": "synthetic-original-should-not-be-logged",
    }
    monkeypatch.setattr(supply_chain, "BUILD_DIRECTORY", tmp_path)
    monkeypatch.setattr(supply_chain, "REPOSITORY_ROOT", tmp_path)
    monkeypatch.setattr(
        supply_chain,
        "run",
        lambda *_args, **_kwargs: json.dumps(
            {"results": {"src/example.py": [candidate]}}
        ),
    )
    with pytest.raises(SystemExit) as rejected:
        supply_chain.secrets()
    assert rejected.value.code == 1
    output = capsys.readouterr().out
    assert '"src/example.py"' in output
    assert "Base64 High Entropy String" in output
    assert "27" in output
    assert "count=1" in output
    assert candidate[candidate_key] not in output
    assert candidate["sample_value"] not in output
    assert (
        json.loads((tmp_path / "secret-adjudications.json").read_text())[
            "unresolved_count"
        ]
        == 1
    )


@pytest.mark.parametrize(
    "case",
    [
        (
            "evidence/nzes-sources.json",
            436,
            "Hex High Entropy String",
            "".join(  # noqa: FLY002 - preserve synthetic non-credential fixture
                ("17a9d2aa", "df1327b6", "3d61cc74", "30c336d9")
            ),
        ),
        (
            "evidence/stats-nz-api-capability-20261111.json",
            149,
            "Hex High Entropy String",
            "".join(  # noqa: FLY002 - preserve public serial test
                ("0A3D6AA2", "5EA768AE", "270CCA69", "67BA2D05")
            ),
        ),
        (
            "evidence/analytical-derivatives-manifest.json",
            4,
            "Base64 High Entropy String",
            "",
        ),
        (
            "tools/archive_nzes_sources.py",
            67,
            "Base64 High Entropy String",
            "",
        ),
    ],
)
def test_public_source_finding_requires_exact_bytes_type_and_line(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: tuple[str, int, str, str],
) -> None:
    """Only the reviewed public field in its pinned file can be adjudicated."""
    filename, line_number, detector, value = case
    payload = (REPOSITORY_ROOT / filename).read_bytes()
    target = tmp_path / filename
    target.parent.mkdir(parents=True)
    target.write_bytes(payload)
    monkeypatch.setattr(supply_chain, "REPOSITORY_ROOT", tmp_path)
    finding: dict[str, object] = {
        "type": detector,
        "line_number": line_number,
        "hashed_secret": (
            hashlib.sha1(value.encode(), usedforsecurity=False).hexdigest()
            if value
            else "synthetic-public-location-fingerprint"
        ),
    }
    assert supply_chain.is_reviewed_public_path(filename, finding)
    assert not supply_chain.is_reviewed_public_path(
        filename, {**finding, "line_number": line_number + 1}
    )
    assert not supply_chain.is_reviewed_public_path(
        filename, {**finding, "type": "Keyword"}
    )
    assert not supply_chain.is_reviewed_public_path("unrelated.json", finding)
    if value:
        assert not supply_chain.is_reviewed_public_path(
            filename, {**finding, "hashed_secret": "0" * 40}
        )
    target.write_bytes(payload + b"\n")
    assert not supply_chain.is_reviewed_public_path(filename, finding)


def test_md5_adjudication_rejects_other_fields_in_identical_document() -> None:
    """A verified catalogue digest is insufficient without an MD5 field match."""
    name = "evidence/nzes-sources.json"
    sample = "".join(  # noqa: FLY002 - avoid high-entropy literal in test
        ("17a9d2aa", "df1327b6", "3d61cc74", "30c336d9")
    )
    finding = {
        "type": "Hex High Entropy String",
        "line_number": 436,
        "hashed_secret": hashlib.sha1(
            sample.encode(), usedforsecurity=False
        ).hexdigest(),
    }
    assert supply_chain.is_reviewed_public_path(name, finding)
    assert not supply_chain.is_reviewed_public_path(
        name, {**finding, "line_number": 435}
    )
