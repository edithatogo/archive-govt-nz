"""Typed orchestration for the repository assurance gate."""

import os
import signal
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import PureWindowsPath

COMMAND_TIMEOUT_SECONDS = 1200


@dataclass(frozen=True, slots=True)
class GateStage:
    """One named, non-interactive repository check."""

    name: str
    command: tuple[str, ...]


_PYTEST_COMMAND = (
    "uv",
    "run",
    "--locked",
    "pytest",
    "--cov=archive_govt_nz",
    "--cov-branch",
    "--cov-report=term-missing",
)
_PYTEST_DISTRIBUTIONS = frozenset({"load", "loadscope", "loadfile", "worksteal"})


def build_stages(
    *,
    pytest_workers: str | None = None,
    pytest_distribution: str = "loadscope",
    pytest_diagnostics: bool = False,
    include_heavy: bool = False,
    profile: str = "release",
) -> tuple[GateStage, ...]:
    """Build the gate sequence with an optional isolated xdist test lane."""
    if profile not in {"pr", "release"}:
        msg = f"unsupported assurance profile: {profile}"
        raise ValueError(msg)
    if pytest_workers is not None and not (
        pytest_workers in {"auto", "logical"} or pytest_workers.isdecimal()
    ):
        msg = "pytest worker count must be auto, logical, or a positive integer"
        raise ValueError(msg)
    if pytest_workers == "0":
        msg = "pytest worker count must be auto, logical, or a positive integer"
        raise ValueError(msg)
    if pytest_distribution not in _PYTEST_DISTRIBUTIONS:
        msg = f"unsupported pytest distribution: {pytest_distribution}"
        raise ValueError(msg)

    pytest_command = _PYTEST_COMMAND
    if pytest_workers is not None:
        pytest_command += ("-n", pytest_workers, "--dist", pytest_distribution)
    if pytest_diagnostics:
        pytest_command += (
            "--verbose",
            "--durations=30",
            "--junitxml=build/pytest-results.xml",
            "-o",
            "console_output_style=count",
        )

    stages = (
        GateStage("lock", ("uv", "lock", "--check")),
        GateStage(
            "conductor",
            ("uv", "run", "--locked", "python", "tools/validate_conductor_state.py"),
        ),
        GateStage(
            "format", ("uv", "run", "--locked", "ruff", "format", "--check", ".")
        ),
        GateStage("lint", ("uv", "run", "--locked", "ruff", "check", ".")),
        GateStage(
            "types",
            ("uv", "run", "--locked", "ty", "check", "--baseline", ".ty-baseline.json"),
        ),
        GateStage("tests", pytest_command),
        GateStage(
            "schemas",
            ("uv", "run", "--locked", "python", "tools/validate_schemas.py"),
        ),
        GateStage(
            "parity",
            ("uv", "run", "--locked", "python", "tools/run_differential_parity.py"),
        ),
        GateStage(
            "mutation",
            ("uv", "run", "--locked", "python", "tools/mutation_resource_policy.py"),
        ),
        GateStage(
            "mutation-versioning",
            ("uv", "run", "--locked", "python", "tools/mutation_versioning.py"),
        ),
        GateStage(
            "mutation-redundancy",
            ("uv", "run", "--locked", "python", "tools/mutation_redundancy.py"),
        ),
        GateStage(
            "mutation-archivebox-pilot",
            ("uv", "run", "--locked", "python", "tools/mutation_archivebox_pilot.py"),
        ),
        GateStage(
            "mutation-batch-eligibility",
            ("uv", "run", "--locked", "python", "tools/mutation_batch_eligibility.py"),
        ),
        GateStage(
            "mutation-global-policy",
            ("uv", "run", "--locked", "python", "tools/mutation_global_policy.py"),
        ),
        GateStage(
            "mutation-adapters",
            ("uv", "run", "--locked", "python", "tools/mutation_adapters.py"),
        ),
        GateStage(
            "mutation-legislation-accounting",
            (
                "uv",
                "run",
                "--locked",
                "python",
                "tools/mutation_legislation_accounting.py",
            ),
        ),
        GateStage(
            "mutation-legislation-reconciliation",
            (
                "uv",
                "run",
                "--locked",
                "python",
                "tools/mutation_legislation_reconciliation.py",
            ),
        ),
        GateStage(
            "mutation-legislation-checkpoint-root",
            (
                "uv",
                "run",
                "--locked",
                "python",
                "tools/mutation_legislation_checkpoint_root.py",
            ),
        ),
        GateStage(
            "mutation-legislation-continuation-integrity",
            (
                "uv",
                "run",
                "--locked",
                "python",
                "tools/mutation_legislation_continuation_integrity.py",
            ),
        ),
        GateStage(
            "mutation-legislation-historical-coverage",
            (
                "uv",
                "run",
                "--locked",
                "python",
                "tools/mutation_legislation_historical_coverage.py",
            ),
        ),
        GateStage(
            "mutation-gazette",
            ("uv", "run", "--locked", "python", "tools/mutation_gazette.py"),
        ),
        GateStage(
            "mutation-medallion",
            ("uv", "run", "--locked", "python", "tools/mutation_medallion.py"),
        ),
        GateStage(
            "mutation-platinum",
            ("uv", "run", "--locked", "python", "tools/mutation_platinum.py"),
        ),
        GateStage(
            "mutation-nlp-bridge",
            ("uv", "run", "--locked", "python", "tools/mutation_nlp_bridge.py"),
        ),
        GateStage(
            "mutation-foi-controls",
            ("uv", "run", "--locked", "python", "tools/mutation_foi_controls.py"),
        ),
        GateStage(
            "mutation-foi-shared",
            ("uv", "run", "--locked", "python", "tools/mutation_foi_shared.py"),
        ),
        GateStage(
            "slops",
            ("uv", "run", "--locked", "python", "tools/check_slops.py"),
        ),
        GateStage(
            "benchmark-cas",
            ("uv", "run", "--locked", "python", "tools/benchmark_cas.py"),
        ),
        GateStage(
            "audit",
            ("uv", "run", "--locked", "python", "tools/supply_chain.py", "audit"),
        ),
        GateStage(
            "licenses",
            ("uv", "run", "--locked", "python", "tools/supply_chain.py", "licenses"),
        ),
        GateStage(
            "secrets",
            ("uv", "run", "--locked", "python", "tools/supply_chain.py", "secrets"),
        ),
        GateStage(
            "sbom",
            ("uv", "run", "--locked", "python", "tools/supply_chain.py", "sbom"),
        ),
    )
    if profile == "pr":
        stages = tuple(
            stage
            for stage in stages
            if not stage.name.startswith("mutation") and stage.name != "benchmark-cas"
        )
    if include_heavy:
        stages += (
            GateStage(
                "gremlins",
                ("uv", "run", "--locked", "python", "tools/run_gremlins.py"),
            ),
            GateStage(
                "profile-scalene",
                ("uv", "run", "--locked", "python", "tools/profile_scalene.py"),
            ),
        )
    return stages


STAGES = build_stages()

Runner = Callable[[tuple[str, ...]], int]


def run_command(command: tuple[str, ...]) -> int:
    """Run one stage without a shell and return its process status."""
    env = dict(os.environ)
    env.setdefault("COVERAGE_CORE", "ctrace")
    env.setdefault("PYTHON_JIT", "0")
    process = subprocess.Popen(
        command,
        env=env,
        start_new_session=(os.name == "posix"),
    )
    try:
        return process.wait(timeout=COMMAND_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            # Killing uv alone leaves pytest/workers holding runner output pipes.
            # Terminate the owned tree before reaping its launcher.
            try:
                subprocess.run(
                    (
                        str(
                            PureWindowsPath(os.environ.get("SYSTEMROOT", r"C:\Windows"))
                            / "System32"
                            / "taskkill.exe"
                        ),
                        "/PID",
                        str(process.pid),
                        "/T",
                        "/F",
                    ),
                    check=False,
                    timeout=30,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.STDOUT,
                )
            finally:
                process.kill()
        process.wait()
        return 124


def run_stages(
    stages: Sequence[GateStage] = STAGES,
    *,
    runner: Runner = run_command,
) -> int:
    """Run stages in order, stopping at the first failure."""
    for stage in stages:
        print(f"==> {stage.name}: {' '.join(stage.command)}", flush=True)
        result = runner(stage.command)
        if result != 0:
            return result
    return 0
