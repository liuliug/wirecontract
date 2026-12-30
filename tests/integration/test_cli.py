"""Integration tests for CLI subcommands and exit codes."""

from __future__ import annotations

from pathlib import Path

from wirecontract import __version__
from wirecontract.cli import main

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "power_switch" / "contract.yaml"


def test_cli_version(capsys: object) -> None:
    rc = main(["--version"])
    assert rc == 0
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    assert __version__ in captured.out


def test_cli_validate_and_invalid(tmp_path: Path) -> None:
    assert main(["validate", str(EXAMPLE)]) == 0
    bad = tmp_path / "bad.yaml"
    bad.write_text("schema_version: v1alpha1\n", encoding="utf-8")
    assert main(["validate", str(bad)]) == 2


def test_cli_run_replay_and_fuzz(tmp_path: Path) -> None:
    trace_file = tmp_path / "trace.json"
    junit_file = tmp_path / "junit.xml"
    fuzz_file = tmp_path / "fuzz.json"

    assert (
        main(
            [
                "run",
                str(EXAMPLE),
                "--transport",
                "virtual",
                "--trace",
                str(trace_file),
                "--junit",
                str(junit_file),
            ]
        )
        == 0
    )
    assert trace_file.is_file()
    assert junit_file.is_file()

    assert (
        main(
            [
                "replay",
                str(trace_file),
                "--transport",
                "virtual",
                "--scenario",
                "lost_ack",
            ]
        )
        == 0
    )
    assert (
        main(["fuzz", str(EXAMPLE), "--seed", "42", "--cases", "50", "--trace", str(fuzz_file)])
        == 0
    )
    assert fuzz_file.is_file()


def test_cli_missing_subprocess_target_returns_exit_3() -> None:
    rc = main(
        [
            "run",
            str(EXAMPLE),
            "--transport",
            "subprocess",
            "--target",
            "nonexistent_binary_wc_device",
        ]
    )
    assert rc == 3
