"""GitHub Actions safety policy contracts."""

import hashlib
import re
from pathlib import Path

import yaml

COMMUNITY_STANDARDS_CHECKOUT = (
    "edithatogo/repository-standards/.github/actions/"
    "community-standards@5b6741ac12f3720834ff8605eeb603fc15f7e683"
)
REVIEWED_MERGE_CONFLICT_REVISION = "f94e23c96bc1a5804a15a0c13d718cc304c72c40"
# Reviewed source-only reusable workflow: blob
# d63877df190fcf1fc0ab3e91d91c70144d552582 at the revision above.
# It checks out only repository-standards and bounds its single job to 12 minutes.
# Updating this caller requires a new source review and explicit digest update.
REVIEWED_MERGE_CONFLICT_CALLERS = {
    "merge-conflict-reconcile.yml": (
        "3519f315a8e6cf55d2906bc1e8d022c3bc34e48b0af0984021333aaabb452f01"
    ),
    "merge-conflict-ci.yml": (
        "a0d7b291cdfc890923ca520b402f3fb869a6679044b32dd7cc164e49fe81702e"
    ),
}
# The manually disabled offline caller delegates both checkouts to blob
# 42a67cb5bef00c408f35af54db4beb80cfc99ac5. Both disable credential
# persistence. Any edit to this caller, including its pin, needs review.
REVIEWED_OFFLINE_CALLER_SHA256 = (
    "22db0955dbce9be0fcdc5a77753d6d5494cfb12cc7779797c367a12e156f70dd"
)
PINNED_ACTION_REFERENCE = re.compile(
    r"^\s*(?:-\s*)?uses:\s+[^@\s]+@([0-9a-f]{40})(?:\s+#.*)?\s*$"
)
NON_LOCAL_ACTION_REFERENCE = re.compile(r"^\s*(?:-\s*)?uses:\s+[^@\s]+@")


def reviewed_merge_conflict_caller(name: str, text: str) -> bool:
    """Recognize only the reviewed caller, including its permission boundaries."""
    return hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest() == REVIEWED_MERGE_CONFLICT_CALLERS.get(name)


def test_workflows_have_read_only_permissions_and_concurrency() -> None:
    """All workflows expose least privilege and bounded concurrency."""
    root = Path(__file__).parents[2]
    workflows = list((root / ".github/workflows").glob("*.yml"))
    assert workflows
    for workflow in workflows:
        text = workflow.read_text(encoding="utf-8")
        assert "permissions:" in text
        assert "contents: read" in text
        assert "concurrency:" in text
        definition = yaml.safe_load(text)
        delegated_checkout = any(
            step.get("uses") == COMMUNITY_STANDARDS_CHECKOUT
            for job in definition.get("jobs", {}).values()
            for step in job.get("steps", [])
        )
        local_checkout = any(
            step.get("uses", "").startswith("actions/checkout@")
            for job in definition.get("jobs", {}).values()
            for step in job.get("steps", [])
        )
        reviewed_caller = reviewed_merge_conflict_caller(workflow.name, text)
        reviewed_offline = (
            workflow.name == "offline-ai-security.yml"
            and hashlib.sha256(workflow.read_bytes()).hexdigest()
            == REVIEWED_OFFLINE_CALLER_SHA256
        )
        assert (
            local_checkout or delegated_checkout or reviewed_caller or reviewed_offline
        )
        assert "uses: actions/checkout@v" not in text


def test_reviewed_conflict_caller_keeps_source_only_boundaries() -> None:
    """Keep the two event paths disjoint and all checkouts delegated."""
    workflows = Path(__file__).parents[2] / ".github/workflows"
    ci = yaml.safe_load((workflows / "ci.yml").read_text("utf-8"))
    assert ci["name"] == "CI"
    assert "pull_request" in ci.get("on", ci.get(True))
    for name in REVIEWED_MERGE_CONFLICT_CALLERS:
        text = (workflows / name).read_text(encoding="utf-8")
        assert reviewed_merge_conflict_caller(name, text)
        definition = yaml.safe_load(text)
        # PyYAML interprets unquoted "on" as True under YAML 1.1.
        events = definition.get("on", definition.get(True))
        assert definition["permissions"] == {
            "contents": "read",
            "pull-requests": "read",
        }
        assert definition["concurrency"] == {
            "group": "merge-conflict-reconciliation",
            "cancel-in-progress": False,
        }
        assert set(definition["jobs"]) == {"reconcile"}
        job = definition["jobs"]["reconcile"]
        assert set(job) == {"cache-mode", "if", "uses", "with"}
        assert job["cache-mode"] == "none"
        assert job["uses"] == (
            "edithatogo/repository-standards/.github/workflows/"
            "reusable-merge-conflict-reconcile.yml@" + REVIEWED_MERGE_CONFLICT_REVISION
        )
        assert job["with"] == {"standards_revision": REVIEWED_MERGE_CONFLICT_REVISION}
        guard = " ".join(job["if"].split())
        if name == "merge-conflict-reconcile.yml":
            assert events == {
                "push": {"branches": ["main"]},
                "schedule": [{"cron": "23 3 * * *"}],
                "workflow_dispatch": None,
            }
            assert guard == (
                "github.actor == github.repository_owner && "
                "github.triggering_actor == github.repository_owner"
            )
        else:
            assert events == {
                "workflow_run": {"workflows": [ci["name"]], "types": ["completed"]}
            }
            assert guard == (
                "github.event_name == 'workflow_run' && "
                "github.event.workflow_run.name == 'CI' && "
                "github.event.workflow_run.path == '.github/workflows/ci.yml' && "
                "github.event.workflow_run.head_repository.id == "
                "github.event.repository.id && "
                "((github.event.workflow_run.event == 'push' && "
                "github.event.workflow_run.head_branch == 'main') || "
                "github.event.workflow_run.event == 'pull_request') && "
                "github.actor_id == github.event.workflow_run.actor.id && "
                "(github.event.workflow_run.actor.id == "
                "github.event.repository.owner.id || "
                "(github.event.workflow_run.actor.type == 'Bot' && "
                "github.event.workflow_run.actor.id == 29139614)) && "
                "(github.triggering_actor == github.actor || "
                "github.triggering_actor == github.repository_owner)"
            )


def test_conflict_caller_exception_rejects_changed_authority_or_source() -> None:
    """Mutable, unknown, executable or more privileged callers fail closed."""
    root = Path(__file__).parents[2]
    workflows = root / ".github/workflows"
    owner = "merge-conflict-reconcile.yml"
    observer = "merge-conflict-ci.yml"
    shared = (
        ("cache-mode: none", "cache-mode: read"),
        (REVIEWED_MERGE_CONFLICT_REVISION, "main"),
        (REVIEWED_MERGE_CONFLICT_REVISION, "0" * 40),
        ("contents: read", "contents: write"),
        ("pull-requests: read", "pull-requests: write"),
        ("cancel-in-progress: false", "cancel-in-progress: true"),
        ("    with:", "    secrets: inherit\n    with:"),
        ("    with:", "    timeout-minutes: 360\n    with:"),
        ("    with:", "    steps:\n      - run: echo untrusted\n    with:"),
        ("reusable-merge-conflict-reconcile.yml@", "unreviewed-workflow.yml@"),
        ("permissions:\n", "permissions: write-all\n"),
    )
    specific = {
        owner: (
            ("github.actor ==", "github.actor !="),
            ("push:", "pull_request_target:"),
            ('branches: ["main"]', 'branches: ["*"]'),
        ),
        observer: (
            ('workflows: ["CI"]', 'workflows: ["*"]'),
            ("workflow_run:", "pull_request_target:"),
            ("github.event_name == 'workflow_run'", "true"),
            ("head_repository.id ==", "head_repository.id !="),
            ("29139614", "123"),
            ("github.actor_id ==", "github.actor_id !="),
            ("'Bot'", "'User'"),
            ("ci.yml", "unreviewed.yml"),
        ),
    }
    for name, mutations in specific.items():
        text = (workflows / name).read_text(encoding="utf-8")
        assert not reviewed_merge_conflict_caller(
            owner if name == observer else observer, text
        )
        for original, replacement in (
            *shared,
            *mutations,
            ("github.triggering_actor ==", "github.triggering_actor !="),
        ):
            assert original in text
            assert not reviewed_merge_conflict_caller(
                name, text.replace(original, replacement)
            )
        assert not reviewed_merge_conflict_caller(
            name, text + "# uses: actions/checkout@main\n"
        )


def test_workflows_use_immutable_action_refs() -> None:
    """Workflow action references must be pinned to full commit SHAs."""
    root = Path(__file__).parents[2]
    workflows = list((root / ".github/workflows").glob("*.yml"))
    assert workflows

    checked_references = 0
    for workflow in workflows:
        for line in workflow.read_text(encoding="utf-8").splitlines():
            if "uses:" not in line:
                continue
            match = NON_LOCAL_ACTION_REFERENCE.match(line)
            if not match:
                continue
            checked_references += 1
            assert PINNED_ACTION_REFERENCE.match(line), line
    assert checked_references > 0
    capture = (root / ".github/workflows/scheduled-capture.yml").read_text(
        encoding="utf-8"
    )
    assert "enable_capture" in capture
    assert "exit 1" in capture
    ci = (root / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "coverage xml" in ci
    assert "codecov/codecov-action@" in ci
    assert "fail_ci_if_error: true" in ci
    assert "id-token: write" in ci
    assert "use_oidc: true" in ci
    assert "sha256sum --check --strict" in ci
    assert "binary: ${{ runner.temp }}/codecovcli_linux" in ci
    assert "skip_validation: true" not in ci
    assert "use_pypi: true" not in ci


def test_workflow_action_version_tags_are_not_immutable() -> None:
    """A mutable remote tag must be recognized and rejected, not skipped."""
    mutable_reference = "      - uses: actions/checkout@v7"
    assert NON_LOCAL_ACTION_REFERENCE.match(mutable_reference)
    assert PINNED_ACTION_REFERENCE.match(mutable_reference) is None


def test_parliament_and_assurance_runtimes_match_the_exact_repository_pin() -> None:
    """Each of these jobs must provision the exact patch before uv sync."""
    root = Path(__file__).parents[2]
    pin = (root / ".python-version").read_text(encoding="utf-8").strip()
    assert re.fullmatch(r"\d+\.\d+\.\d+", pin)
    for filename in ("ci.yml", "parliament-continuation.yml", "fuzz-boundaries.yml"):
        workflow = yaml.safe_load(
            (root / ".github/workflows" / filename).read_text(encoding="utf-8")
        )
        for job in workflow["jobs"].values():
            selected = [
                step["with"]["python-version"]
                for step in job["steps"]
                if step.get("uses", "").startswith(
                    ("actions/setup-python@", "astral-sh/setup-uv@")
                )
                and "python-version" in step.get("with", {})
            ]
            assert selected == [pin], filename


def test_workflow_and_package_patch_literals_follow_repository_pin() -> None:
    """Keep the 3.15 runtime and its in-job version assertions in sync."""
    root = Path(__file__).parents[2]
    pin = (root / ".python-version").read_text(encoding="utf-8").strip()
    for path in [
        *(root / ".github/workflows").glob("*.yml"),
        root / "scripts/smoke-package.sh",
    ]:
        text = path.read_text(encoding="utf-8")
        for version in re.findall(r"\b3\.15\.\d+\b", text):
            assert version == pin, path.name
        for patch in re.findall(
            r"version_info\[:3\]\s*==\s*\(3,\s*15,\s*(\d+)\)", text
        ):
            assert f"3.15.{patch}" == pin, path.name


def test_ci_fetches_history_for_commit_bound_authority() -> None:
    """Authority lineage tests need the pinned historical commits available."""
    root = Path(__file__).parents[2]
    text = (root / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "fetch-depth: 0" in text


def test_ci_assurance_timeout_covers_windows_full_harness() -> None:
    """Cross-platform gates must leave time for the final supply-chain steps."""
    root = Path(__file__).parents[2]
    text = (root / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    assert workflow["jobs"]["quality"]["timeout-minutes"] == (
        "${{ matrix.os == 'windows-latest' && 60 || 30 }}"
    )
    steps = workflow["jobs"]["quality"]["steps"]
    optional = [step for step in steps if step.get("continue-on-error")]
    assert [step["id"] for step in optional] == [
        "codecov_download",
        "codecov_upload",
    ]
    required = {step.get("name"): step for step in steps}
    assert "tools/check.py" in required["Run locked assurance gate"]["run"]
    gate = required["Run locked assurance gate"]
    assert gate["timeout-minutes"] == 55
    assert "!= 'windows-latest'" in gate["if"]
    native = required["Run native Windows locked assurance gate"]
    assert "== 'windows-latest'" in native["if"]
    assert native["shell"] == "pwsh"
    assert native["timeout-minutes"] == 55
    assert "tools/windows_assurance.py" in native["run"]
    assert "exit $LASTEXITCODE" in native["run"]
    assert "Start-Transcript" not in native["run"]
    assert "set -o pipefail" in gate["run"]
    assert "2>&1 | tee build/assurance.log" in gate["run"]
    diagnostics = required["Preserve Windows assurance diagnostics"]
    assert "always()" in diagnostics["if"]
    assert "windows-latest" in diagnostics["if"]
    assert diagnostics["with"]["path"] == "build/assurance.log"
    assert diagnostics["with"]["if-no-files-found"] == "error"
    artifact = required["Preserve required local coverage evidence"]
    assert artifact["with"]["path"] == "coverage.xml"
    assert artifact["with"]["if-no-files-found"] == "error"
    assert "always()" in artifact["if"]
    assert "steps.codecov_download.outcome == 'success'" in optional[1]["if"]
    warning = required["Report external coverage upload failure"]
    assert "steps.codecov_download.outcome == 'failure'" in warning["if"]
    assert "steps.codecov_upload.outcome == 'failure'" in warning["if"]
    assert "::warning::" in warning["run"]


def test_health_discovery_preserves_failure_receipts() -> None:
    """Hosted source failures must still upload the bounded discovery receipt."""
    root = Path(__file__).parents[2]
    workflow = (root / ".github/workflows/scheduled-health-discovery.yml").read_text(
        encoding="utf-8"
    )
    upload = workflow.split("uses: actions/upload-artifact@", maxsplit=1)[1]
    assert "if: always()" in upload
    assert "build/live/health-discovery.json" in upload
    assert "build/live/health-discovery-heartbeat.json" in upload
    assert "build/live/health-discovery-report.md" in upload
    assert "if-no-files-found: error" in upload
    assert "id: discovery" in workflow
    assert "if: always()" in workflow
    assert "steps.discovery.outcome" in workflow
    assert "archive_govt_nz.health_heartbeat" in workflow
    assert "--previous" not in workflow
    assert "--report-output build/live/health-discovery-report.md" in workflow


def test_health_discovery_schedule_is_read_only_and_does_not_need_secrets() -> None:
    """The scheduled Health lane stays metadata-only and credential-free."""
    root = Path(__file__).parents[2]
    workflow = yaml.safe_load(
        (root / ".github/workflows/scheduled-health-discovery.yml").read_text(
            encoding="utf-8"
        )
    )

    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"] == {
        "group": "scheduled-health-discovery",
        "cancel-in-progress": False,
    }
    assert "${{ secrets." not in yaml.safe_dump(workflow)
    steps = workflow["jobs"]["discover"]["steps"]
    assert [step.get("name") for step in steps if "name" in step] == [
        "Discover health metadata",
        "Record bounded operations heartbeat",
    ]
    discovery = next(
        step for step in steps if step.get("name") == "Discover health metadata"
    )
    assert "capture" not in discovery["run"]
    assert "normalize" not in discovery["run"]


def test_optional_workflow_arguments_use_shell_arrays() -> None:
    """Optional CLI values must preserve argument boundaries and empty state."""
    root = Path(__file__).parents[2]
    cases = (
        (
            root / ".github/workflows/scheduled-gazette-harvest.yml",
            "BACKFILL_ARGS=()",
            '"${BACKFILL_ARGS[@]}"',
            "$BACKFILL_FLAG",
        ),
        (
            root / ".github/workflows/global-ckan-harvest-huggingface.yml",
            "EXTRA_ARGS=()",
            '"${EXTRA_ARGS[@]}"',
            "$EXTRA_ARGS",
        ),
    )
    for path, declaration, expansion, unsafe_expansion in cases:
        workflow = path.read_text(encoding="utf-8")
        assert declaration in workflow
        assert expansion in workflow
        assert unsafe_expansion not in workflow


def test_parliament_handover_requires_trusted_serial_execution() -> None:
    """Only trusted main may run; artifacts cannot become a recursive state export."""
    root = Path(__file__).parents[2]
    workflow = yaml.safe_load(
        (root / ".github/workflows/parliament-continuation.yml").read_text()
    )
    assert workflow["permissions"] == {"contents": "read", "actions": "read"}
    assert workflow["concurrency"]["cancel-in-progress"] is False
    job = workflow["jobs"]["continue"]
    assert "github.ref == 'refs/heads/main'" in job["if"]
    assert "github.repository == 'edithatogo/archive-govt-nz'" in job["if"]
    uploads = [
        step
        for step in job["steps"]
        if "actions/upload-artifact@" in step.get("uses", "")
    ]
    assert len(uploads) == 1
    assert uploads[0]["with"]["path"] == "build/parliament-hosted/receipt.json"
    assert uploads[0]["if"] == "always()"
    continuation = next(
        step
        for step in job["steps"]
        if step.get("name") == "Restore and continue approved reports"
    )
    assert "${{ inputs." not in continuation["run"]
    assert '"$OPERATION"' in continuation["run"]
    assert '--max-batches "$MAX_BATCHES"' in continuation["run"]
    for option, variable in (
        ("hold-source-id", "HOLD_SOURCE_ID"),
        ("failed-run", "FAILED_RUN"),
        ("failure-sha", "FAILURE_SHA"),
        ("failure-revision", "FAILURE_REVISION"),
    ):
        assert "--" + option + ' "$' + variable + '"' in continuation["run"]
    assert job["env"]["HF_HUB_DISABLE_XET"] == "1"


def test_parliament_schedule_has_numeric_hold_default_without_dispatch_inputs() -> None:
    """Cron has no inputs; a falsey numeric zero must not select an empty input."""
    root = Path(__file__).parents[2]
    workflow = yaml.safe_load(
        (root / ".github/workflows/parliament-continuation.yml").read_text()
    )
    continuation = next(
        step
        for step in workflow["jobs"]["continue"]["steps"]
        if step.get("name") == "Restore and continue approved reports"
    )
    assert continuation["env"]["HOLD_SECONDS"] == "${{ inputs.hold_seconds || '0' }}"
    assert '--hold-seconds "$HOLD_SECONDS"' in continuation["run"]
