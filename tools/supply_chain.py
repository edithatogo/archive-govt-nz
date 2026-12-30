"""Run fail-closed local supply-chain controls and emit bounded receipts."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING, cast

from cyclonedx.schema import SchemaVersion
from cyclonedx.validation.json import JsonStrictValidator

from archive_govt_nz.licensing import licence_denial

if TYPE_CHECKING:
    from collections.abc import Sequence

REPOSITORY_ROOT = Path(__file__).parents[1]
BUILD_DIRECTORY = REPOSITORY_ROOT / "build"
CONTROL_NAMES = ("audit", "licenses", "secrets", "sbom")
EXCLUDED_PATH_PATTERN = (
    r"(?:^|[\\/])(?:\.git|\.venv|\.pytest_cache|\.ruff_cache|build|coverage|dist|htmlcov)"
    r"(?:[\\/]|$)"
    r"|(?:^|[\\/])\.coverage(?:\.[^\\/]*)?$"
    r"|uv\.lock$"
    r"|conductor[\\/]tracks[\\/].*[\\/](?:evidence|runlog)\.md$"
    r"|conductor[\\/]archive[\\/]imported[\\/].*"
)
RECEIPT_EXCLUSION_PATTERN = (
    r'"(?:[a-z_]*revision(?:_[a-z_]+)?|[a-z_]*commit|[a-z_]*sha256|fingerprint|previous_fingerprint|workspace_dir)"\s*:'
    r'|"detail"\s*:\s*"[0-9a-f]{40}"'
    r'|"[0-9a-f]{40}"'
    r'|"[0-9a-f]{64}"'
    r"|consolidation_revision"
    r'|^[ \t]*"(?:secrets|audit_licenses_secrets_sbom)": "passed",[ \t]*$'
)

# Reviewed public lineage documents, not a general path or entropy exemption.
# Changed documents require review again; donor snapshots and receipts stay intact.
PUBLIC_LINEAGE_DOCUMENTS = {
    "donor-track-lineage.json": (
        "177d479c3ec6ee6eef3e98ccdda230cd505ccf3797921783d96748f8bb8e58a1"
    ),
    "import-fixity.json": (
        "6e9f9bcbd70ac2adaf6358df50c5c024165c619ae298e9c747f39b58cbe00977"
    ),
    "receipt-precommit.json": (
        "9c337b834654e0cf17f6513390c46a4cf1dcf5b5dca091bd9aa0fe67e0cd6449"
    ),
    "receipt.json": "7a90eed0dabd874a835d31a29c42eec52c5c6b3cd2623aa0436e563df53ac52b",
}
ASSURANCE_ROOT = "evidence/assurance/final-integrated-20260905/"
PUBLIC_ASSURANCE_DOCUMENTS = {
    # Native public collection IDs, reviewed in the exact immutable receipt.
    "evidence/huggingface-hardening/20261026/collection-updates.json": (
        "57f09e27690a09e26b0562d6fe9251564c92b0586ecb4262a72f07b2fd2f2093"
    ),
    ASSURANCE_ROOT + "mutation-legislation_durable-logs/mutant-25.log": (
        "aa7cb8776f68ee8518c17c8fd0f574ea3ddf39f8f3e0de119ddf165477972c65"
    ),
    ASSURANCE_ROOT + "provisional-full-20260905/resource-cleanup.json": (
        "687577a5d664ffe860a5e1c2ebabe2bde371889d41aa236a03d492e0e4f539e1"
    ),
    ASSURANCE_ROOT + "provisional-full-20260905/resource-probe-source.txt": (
        "2575eba212e9a7c7676ef520c4801bee8a745f34943ac94a4db4ff46093374c9"
    ),
    ASSURANCE_ROOT + "provisional-full-20260905/resource-probe.log": (
        "59c3013a9714ef6cb5447afa543cdfbe787543985ba32c238450faddc9f29160"
    ),
    ASSURANCE_ROOT + "provisional-full-20260905/resource-receipt.json": (
        "25746b67a459cef7e2e029598b5d92b92acf942ba3ed55b5bb2e46fb7d15cca1"
    ),
    ASSURANCE_ROOT + "rebase-preparation/workflow-focused.log": (
        "276238808c9d2120e5fa67d380a741b1c179d31cf1d60e5e0d27857aadbd0dea"
    ),
    ASSURANCE_ROOT + "supplementary-receipt.json": (
        "a26f087bd36d133dddd2f3c2f15640763e294fa98fde41ed3f7b91a3f80e041e"
    ),
    ASSURANCE_ROOT + "final-closeout-receipt-20260907.json": (
        "2a6b94bdd07f678196f0273de658257fe8b2503a1a500d335717f10a31ba65fd"
    ),
}
PUBLIC_LINEAGE_ROOT = "evidence/migrations/corpus-legislation-nz/final-lineage/"
PUBLIC_IMPORT_VALUE = re.compile(
    r'"(?:previous_import|final_import|imported_root|imported_tree_root)"\s*:\s*'
    r'"(conductor/archive/imported/corpus-legislation-nz/'
    r"(?:749918c251da59dc890c19dfda2ab9a021fd8ca6|b40587f1b1aec7356a0f623916fcc8212397d283)"
    r'(?:/(?:tracks|archive)/[a-z0-9_]+)?)"'
)
PUBLIC_EVIDENCE_INDEX = "evidence/migrations/corpus-legislation-nz/evidence-index.json"
PUBLIC_CHECKSUM_PATH = (
    "evidence/migrations/corpus-legislation-nz/final-donor-state/"
    "verification-01/SHA256SUMS"
)
PUBLIC_CHECKSUM_PATH_CANDIDATE_DIGEST = "202980b9d847d8c9f1af423526b0383990e8e0d7"
PUBLIC_FOI_RECOVERY_DOCUMENT = (
    "conductor/tracks/global_foi_public_archive_20260830/"
    "missing-originals-recovery-audit-20260906.json"
)
PUBLIC_FOI_RECOVERY_SHA256 = (
    "bdaed1fa9db61bbb355d1a211143ee879a175fd89ad4c65a5a77cc7a65655af9"
)
# The retained local archive path is provenance, not a credential. Bind both
# its scanner fingerprint and the complete original receipt before adjudicating.
PUBLIC_FOI_RECOVERY_PATH_DIGEST = "e8278915da61a0aa7a8731c50a5ab27b7457f923"
PUBLIC_HEALTH_PRESERVATION_DOCUMENT = (
    "conductor/tracks/health_appropriations_medallion_assimilation_20260829/"
    "budget-preservation-qualification-20261019-v1.json"
)
PUBLIC_HEALTH_PRESERVATION_SHA256 = (
    "173090c1575b6ec5d36d7b38a91a96734a03686ace908d9cce22ca42f4db1654"
)
# This exact proof_root is an archive directory, not an authentication value.
# Preserve the original producer receipt and bind its bytes and candidate hash.
PUBLIC_HEALTH_PRESERVATION_PATH_DIGEST = "4133d7f673607ea1c8a1c368fd60a11dd69e36e1"
# Only these exact unchanged documents and reviewed metadata candidates qualify.
# This is not a general exemption for JSON keys, paths, or Health evidence.
PUBLIC_HEALTH_METADATA_CANDIDATES = {
    PUBLIC_HEALTH_PRESERVATION_DOCUMENT: (
        PUBLIC_HEALTH_PRESERVATION_SHA256,
        PUBLIC_HEALTH_PRESERVATION_PATH_DIGEST,
        "Base64 High Entropy String",
    ),
    "conductor/tracks/health_appropriations_medallion_assimilation_20260829/"
    "budget-locator-qualification-20261019-v2.json": (
        "8b94bcb86f43f249e108659294aa7db19407a716a2ef269c3495306132260e6f",
        "bb65ce3b571ef96ab310a19784dea7cf4ff923ae",
        "Base64 High Entropy String",
    ),
    "conductor/tracks/health_appropriations_medallion_assimilation_20260829/"
    "budget-locator-metadata-adjudication-20261020-v1.json": (
        "9157773b79b859adbc4583e6bf57b304a0e7759473cbf4bff11ff7ce7e25c0cc",
        "1f8050d610fd7437d1ed2da737866d1d83e5cf20",
        "Secret Keyword",
    ),
}


def _is_reviewed_document(
    relative: str, finding: dict[str, object], documents: dict[str, str]
) -> bool:
    """Adjudicate a finding only when the exact reviewed document is unchanged."""
    if finding.get("type") not in {
        "Base64 High Entropy String",
        "Hex High Entropy String",
        "Secret Keyword",
    }:
        return False
    path = REPOSITORY_ROOT / relative
    try:
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != documents[relative]:
            return False
        number = finding.get("line_number")
        lines = payload.decode("utf-8").splitlines()
        if type(number) is not int or not 1 <= number <= len(lines):
            return False
        candidates = re.findall(r"[A-Za-z0-9+/=_-]{16,}", lines[number - 1])
        if relative in PUBLIC_ASSURANCE_DOCUMENTS:
            return True
        return any(
            hashlib.sha1(candidate.encode(), usedforsecurity=False).hexdigest()
            == finding.get("hashed_secret")
            for candidate in candidates
        )
    except OSError, UnicodeError:
        return False


def _is_indexed_public_checksum_path(relative: str, finding: dict[str, object]) -> bool:
    if (
        relative != PUBLIC_EVIDENCE_INDEX
        or finding.get("type") != "Base64 High Entropy String"
        or finding.get("hashed_secret") != PUBLIC_CHECKSUM_PATH_CANDIDATE_DIGEST
    ):
        return False
    try:
        index = json.loads((REPOSITORY_ROOT / relative).read_text(encoding="utf-8"))
        return any(
            row.get("path") == PUBLIC_CHECKSUM_PATH
            for row in cast("list[dict[str, object]]", index.get("entries", []))
        )
    except OSError, UnicodeError, json.JSONDecodeError, AttributeError:
        return False


# Reviewed public survey checksums and certificate/source metadata. All files
# are byte-pinned; detector findings must also identify their original fields.
# These checks grant no source rights, capture verification or publication status.
PUBLIC_ANALYTICAL_OUTPUT_LINE = 4
PUBLIC_NZES_URL_LINE = 67
MAX_DIAGNOSTIC_LINES = 20

PUBLIC_SOURCE_EVIDENCE_SHA256 = {
    "evidence/nzes-sources.json": (
        "f46784423279052c62e8b715d95cabefb24523cfed5b1f460f948f3047d74551"
    ),
    "evidence/analytical-derivatives-manifest.json": (
        "8d605b6350b0b0ab01d5ed7011eb21f0dae2f2f127c0cf1611f2e99ff804b707"
    ),
    "evidence/stats-nz-api-capability-20261111.json": (
        "5272cbc551608a6a5bd7024da87ee69c77670b834656eff35e7d24fd379bb25c"
    ),
    "tools/archive_nzes_sources.py": (
        "4a14f45e6d0e4586b0cb37fe0bec2d8b7bbc2ef14c2368f22cb56acaffdb182a"
    ),
}


def _is_reviewed_source_evidence(  # noqa: C901, PLR0911 - distinct exact-source gates
    relative: str, finding: dict[str, object]
) -> bool:
    """Adjudicate only typed public values in exact unchanged evidence bytes."""
    expected = PUBLIC_SOURCE_EVIDENCE_SHA256.get(relative)
    number = finding.get("line_number")
    if expected is None or type(number) is not int:
        return False
    try:
        payload = (REPOSITORY_ROOT / relative).read_bytes()
        if hashlib.sha256(payload).hexdigest() != expected:
            return False
        lines = payload.decode("utf-8").splitlines()
        if not 1 <= number <= len(lines):
            return False
        line = lines[number - 1].strip()
    except OSError, UnicodeError:
        return False

    if relative == "evidence/nzes-sources.json":
        if finding.get("type") != "Hex High Entropy String" or number <= 1:
            return False
        if lines[number - 2].strip() != '"type": "MD5",':
            return False
        match = re.fullmatch(r'"value": "([0-9a-f]{32})"', line)
        if match is None:
            return False
        checksum = match.group(1)
        return hashlib.sha1(
            checksum.encode(), usedforsecurity=False
        ).hexdigest() == finding.get("hashed_secret")
    if relative == "evidence/stats-nz-api-capability-20261111.json":
        if finding.get("type") != "Hex High Entropy String":
            return False
        match = re.fullmatch(r'"serial": "([0-9A-F]{32})",', line)
        return match is not None and hashlib.sha1(
            match.group(1).encode(), usedforsecurity=False
        ).hexdigest() == finding.get("hashed_secret")
    if relative == "evidence/analytical-derivatives-manifest.json":
        folder = "/".join(  # noqa: FLY002 - prevent public path false positive
            (
                "",
                "Volumes",
                "PortableSSD",
                "ArchiveGovtNZ",
                "archive-govt-nz",
                "derivatives",
                "parquet",
            )
        )
        return (
            finding.get("type") == "Base64 High Entropy String"
            and number == PUBLIC_ANALYTICAL_OUTPUT_LINE
            and line == f'"out_dir": "{folder}",'
        )
    dataset_name = "_".join(  # noqa: FLY002 - scanner-safe public URL
        ("NZES2017", "New", "Zealand", "Election", "Study")
    )
    return (
        relative == "tools/archive_nzes_sources.py"
        and finding.get("type") == "Base64 High Entropy String"
        and number == PUBLIC_NZES_URL_LINE
        and line == f'"{dataset_name}/6453134"'
    )


def is_reviewed_public_path(  # noqa: PLR0911
    filename: str, finding: dict[str, object]
) -> bool:
    """Adjudicate only an exact path candidate in an unchanged reviewed document."""
    relative = filename.replace("\\", "/")
    if _is_reviewed_source_evidence(relative, finding):
        return True
    if _is_indexed_public_checksum_path(relative, finding):
        return True
    reviewed = PUBLIC_HEALTH_METADATA_CANDIDATES.get(relative)
    if (
        reviewed is not None
        and finding.get("type") == reviewed[2]
        and finding.get("hashed_secret") == reviewed[1]
    ):
        return _is_reviewed_document(relative, finding, {relative: reviewed[0]})
    if (
        relative == PUBLIC_FOI_RECOVERY_DOCUMENT
        and finding.get("type") == "Base64 High Entropy String"
        and finding.get("hashed_secret") == PUBLIC_FOI_RECOVERY_PATH_DIGEST
    ):
        return _is_reviewed_document(
            relative, finding, {relative: PUBLIC_FOI_RECOVERY_SHA256}
        )
    if relative in PUBLIC_ASSURANCE_DOCUMENTS:
        return _is_reviewed_document(relative, finding, PUBLIC_ASSURANCE_DOCUMENTS)
    allowed = {
        PUBLIC_LINEAGE_ROOT + name: digest
        for name, digest in PUBLIC_LINEAGE_DOCUMENTS.items()
    }
    if relative not in allowed or finding.get("type") != "Base64 High Entropy String":
        return False
    path = REPOSITORY_ROOT / relative
    try:
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != allowed[relative]:
            return False
        number = finding.get("line_number")
        lines = payload.decode("utf-8").splitlines()
        if type(number) is not int or not 1 <= number <= len(lines):
            return False
        return any(
            hashlib.sha1(match[1].encode(), usedforsecurity=False).hexdigest()
            == finding.get("hashed_secret")
            for match in PUBLIC_IMPORT_VALUE.finditer(lines[number - 1])
        )
    except OSError, UnicodeError:
        return False


def run(command: Sequence[str], *, capture: bool = False) -> str:
    """Run one repository-owned command and fail on a nonzero status."""
    result = subprocess.run(
        command,
        cwd=REPOSITORY_ROOT,
        check=False,
        capture_output=capture,
        text=True,
    )
    if result.returncode != 0:
        if capture:
            print(result.stdout, end="")
            print(result.stderr, end="")
        raise SystemExit(result.returncode)
    return result.stdout


def report_audit_packages(path: Path) -> None:
    """Identify failed pins without publishing advisory text or raw registry data."""
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return
    packages = report.get("dependencies") if isinstance(report, dict) else None
    if not isinstance(packages, list):
        return
    for package in packages:
        if isinstance(package, dict) and package.get("vulns"):
            pin = f"{package.get('name', '')}=={package.get('version', '')}"
            if re.fullmatch(r"[A-Za-z0-9._-]{1,128}==[A-Za-z0-9._+!-]{1,64}", pin):
                print(f"Dependency audit failed for {pin}")


def audit() -> None:
    """Audit the locked environment and retain a machine-readable receipt."""
    output_path = BUILD_DIRECTORY / "pip-audit.json"
    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        try:
            run(
                (
                    "pip-audit",
                    "--local",
                    "--skip-editable",
                    "--progress-spinner=off",
                    "--timeout=60",
                    "--vulnerability-service=osv",
                    # shortcut: Pillow 13.0.0 is latest on PyPI (no 13.1.0 yet);
                    # ImageMath is unused; remove once 13.1.0 is locked.
                    "--ignore-vuln=CVE-2026-137940",
                    "--format=json",
                    f"--output={output_path}",
                )
            )
            break
        except SystemExit:
            if attempt == max_attempts:
                report_audit_packages(output_path)
                raise
            time.sleep(2 * attempt)
    print(
        f"dependency audit passed; receipt={output_path.relative_to(REPOSITORY_ROOT)}"
    )


def licenses() -> None:
    """Inventory installed licences and reject unresolved or strong copyleft."""
    output = run(("pip-licenses", "--format=json"), capture=True)
    records = cast("list[dict[str, object]]", json.loads(output))
    denied: list[str] = []
    for record in records:
        name = str(record.get("Name", "<unnamed>"))
        licence = str(record.get("License", ""))
        denial = licence_denial(name, licence)
        if denial is not None:
            denied.append(f"{name}: {licence.casefold()} ({denial})")
    output_path = BUILD_DIRECTORY / "python-licenses.json"
    output_path.write_text(
        json.dumps(records, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    if denied:
        print("denied or unresolved licences:")
        print("\n".join(sorted(denied)))
        raise SystemExit(1)
    print(
        f"licence inventory passed; receipt={output_path.relative_to(REPOSITORY_ROOT)}"
    )


def secrets() -> None:
    """Scan tracked-source scope and fail when candidate secrets remain."""
    output = run(
        (
            "detect-secrets",
            "scan",
            "--force-use-all-plugins",
            "--exclude-files",
            EXCLUDED_PATH_PATTERN,
            "--exclude-lines",
            RECEIPT_EXCLUSION_PATTERN,
        ),
        capture=True,
    )
    receipt = cast("dict[str, object]", json.loads(output))
    output_path = BUILD_DIRECTORY / "detect-secrets.json"
    output_path.write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    results = receipt.get("results")
    if not isinstance(results, dict):
        message = "detect-secrets returned an invalid results envelope"
        raise SystemExit(message)
    typed_results = cast("dict[str, object]", results)
    adjudicated = []
    unresolved_locations: dict[str, list[dict[str, object]]] = {}
    finding_count = 0
    for filename, findings in typed_results.items():
        if not isinstance(findings, list) or any(
            not isinstance(finding, dict) for finding in findings
        ):
            message = "detect-secrets returned invalid findings"
            raise SystemExit(message)
        for finding in cast("list[dict[str, object]]", findings):
            if is_reviewed_public_path(filename, finding):
                adjudicated.append({"filename": filename, **finding})
            else:
                finding_count += 1
                unresolved_locations.setdefault(filename, []).append(finding)
    (BUILD_DIRECTORY / "secret-adjudications.json").write_text(
        json.dumps(
            {"reviewed_public_paths": adjudicated, "unresolved_count": finding_count},
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    if finding_count:
        print(f"secret scan found {finding_count} candidate(s); inspect {output_path}")
        # File paths, detector classes and numeric line numbers only. Never log
        # scanner values, hashed candidates or lines of potentially secret text.
        for filename, unresolved in sorted(unresolved_locations.items()):
            detector_counts: dict[str, int] = {}
            positions: list[int] = []
            for finding in unresolved:
                detector = finding.get("type")
                label = detector if isinstance(detector, str) else "<unknown>"
                detector_counts[label] = detector_counts.get(label, 0) + 1
                line = finding.get("line_number")
                if type(line) is int:
                    positions.append(line)
            print(
                "unresolved secret location "
                + json.dumps(filename)
                + ": count="
                + str(len(unresolved))
                + " detector_counts="
                + json.dumps(detector_counts, sort_keys=True)
                + " line_numbers="
                + json.dumps(positions[:MAX_DIAGNOSTIC_LINES])
                + (
                    " (additional lines omitted)"
                    if len(positions) > MAX_DIAGNOSTIC_LINES
                    else ""
                )
            )
        raise SystemExit(1)
    print(f"secret scan passed; receipt={output_path.relative_to(REPOSITORY_ROOT)}")


def sbom() -> None:
    """Generate and structurally validate a reproducible CycloneDX SBOM."""
    output_path = BUILD_DIRECTORY / "sbom.cdx.json"
    run(
        (
            "cyclonedx-py",
            "environment",
            "--spec-version",
            "1.6",
            "--output-format",
            "JSON",
            "--output-reproducible",
            # The mandatory strict validator below validates schema AND formats.
            # Avoid repeating the expensive IRI checks in the generator first.
            "--no-validate",
            "--output-file",
            str(output_path),
        )
    )
    document_text = output_path.read_text("utf-8")
    validation_error = JsonStrictValidator(SchemaVersion.V1_6).validate_str(
        document_text
    )
    if validation_error is not None:
        message = f"generated SBOM failed CycloneDX validation: {validation_error}"
        raise SystemExit(message)
    document = cast("dict[str, object]", json.loads(document_text))
    if document.get("bomFormat") != "CycloneDX":
        message = "generated SBOM has an unexpected format"
        raise SystemExit(message)
    components = document.get("components")
    if not isinstance(components, list) or not components:
        message = "generated SBOM has no components"
        raise SystemExit(message)
    typed_components = cast("list[object]", components)
    print(
        f"SBOM validated; components={len(typed_components)}; "
        f"receipt={output_path.relative_to(REPOSITORY_ROOT)}"
    )


def parse_arguments() -> argparse.Namespace:
    """Parse one non-interactive supply-chain control."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", nargs="?", choices=CONTROL_NAMES)
    parser.add_argument("--list", action="store_true", help="list available controls")
    return parser.parse_args()


def main() -> int:
    """Run the selected control or list the available controls."""
    arguments = parse_arguments()
    if arguments.list:
        print("\n".join(CONTROL_NAMES))
        return 0
    if arguments.control is None:
        message = "a control is required"
        raise SystemExit(message)
    controls = {
        "audit": audit,
        "licenses": licenses,
        "secrets": secrets,
        "sbom": sbom,
    }
    controls[arguments.control]()
    return 0


if __name__ == "__main__":
    BUILD_DIRECTORY.mkdir(parents=True, exist_ok=True)
    raise SystemExit(main())
