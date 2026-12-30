"""Command-line interface for WireContract."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from typing import Literal

from wirecontract import __version__
from wirecontract.errors import ContractValidationError, TraceError, TransportError
from wirecontract.fuzz import fuzz_parser
from wirecontract.models import Contract
from wirecontract.replay import replay_trace
from wirecontract.report import format_terminal_summary, write_junit_xml
from wirecontract.runner import ContractRunner
from wirecontract.schema import load_contract_file
from wirecontract.trace import write_trace
from wirecontract.transport.base import Transport
from wirecontract.transport.serial import SerialTransport
from wirecontract.transport.subprocess import SubprocessTransport
from wirecontract.transport.virtual import VirtualLoopback


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wirecontract",
        description="Deterministic contract testing for embedded binary communication protocols.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"wirecontract {__version__}",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Validate a YAML protocol contract.")
    p_val.add_argument("contract", help="Path to contract YAML file.")

    p_run = sub.add_parser("run", help="Run contract scenarios against a transport.")
    p_run.add_argument("contract", help="Path to contract YAML file.")
    _add_transport_args(p_run)
    p_run.add_argument(
        "--scenario",
        action="append",
        dest="scenarios",
        help="Scenario ID to execute (repeatable). Defaults to all scenarios.",
    )
    p_run.add_argument("--trace", help="Path to write JSON trace output.")
    p_run.add_argument("--junit", help="Path to write JUnit XML output.")

    p_rep = sub.add_parser("replay", help="Replay scenarios recorded in a trace JSON file.")
    p_rep.add_argument("trace_file", help="Path to recorded JSON trace.")
    _add_transport_args(p_rep)
    p_rep.add_argument("--scenario", help="Specific scenario ID to replay.")
    p_rep.add_argument("--trace", help="Path to write new JSON trace output.")
    p_rep.add_argument("--junit", help="Path to write JUnit XML output.")

    p_fuzz = sub.add_parser("fuzz", help="Run deterministic fuzz tests against StreamParser.")
    p_fuzz.add_argument("contract", help="Path to contract YAML file.")
    p_fuzz.add_argument("--seed", type=int, default=42, help="Deterministic PRNG seed.")
    p_fuzz.add_argument("--cases", type=int, default=200, help="Number of fuzz cases to run.")
    p_fuzz.add_argument("--trace", help="Path to write fuzz JSON output.")

    return parser


def _add_transport_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--transport",
        choices=["virtual", "subprocess", "serial"],
        default="virtual",
        help="Transport backend to test against.",
    )
    parser.add_argument("--target", help="Executable path for subprocess transport.")
    parser.add_argument("--port", help="Serial port (e.g. COM7 or /dev/ttyUSB0).")
    parser.add_argument("--baud", type=int, default=115200, help="Serial baud rate.")


def _make_transport_factory(
    args: argparse.Namespace,
    contract: Contract | None,
) -> tuple[Callable[[], Transport], Literal["virtual", "monotonic"]]:
    if args.transport == "virtual":
        if contract is None:
            raise ContractValidationError("Virtual transport requires a contract snapshot")
        return (lambda: VirtualLoopback(contract)), "virtual"
    if args.transport == "subprocess":
        if not args.target:
            raise ContractValidationError("--target is required for --transport subprocess")
        return (lambda: SubprocessTransport(args.target)), "virtual"
    if not args.port:
        raise ContractValidationError("--port is required for --transport serial")
    return (lambda: SerialTransport(args.port, args.baud)), "monotonic"


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return 0 if code == 0 else 2

    try:
        if args.command == "validate":
            contract = load_contract_file(args.contract)
            print(
                f"VALID {contract.name} ({contract.schema_version}): "
                f"{len(contract.messages)} messages, {len(contract.scenarios)} scenarios"
            )
            return 0

        if args.command == "run":
            contract = load_contract_file(args.contract)
            if args.transport == "serial" and not args.scenarios:
                raise ContractValidationError(
                    "Serial transport requires --scenario (one pre-reset scenario at a time)"
                )
            factory, time_mode = _make_transport_factory(args, contract)
            runner = ContractRunner(
                contract,
                factory,
                transport_name=args.transport,
                time_mode=time_mode,
            )
            try:
                result = runner.run_all(args.scenarios)
            except KeyError as exc:
                raise ContractValidationError(str(exc)) from exc
            print(format_terminal_summary(result))
            if args.trace:
                write_trace(result, args.trace)
                print(f"JSON trace: {args.trace}")
            if args.junit:
                write_junit_xml(result, args.junit)
                print(f"JUnit XML: {args.junit}")
            return result.exit_code

        if args.command == "replay":
            # Load contract snapshot if needed by virtual transport.
            from wirecontract.schema import load_contract_dict
            from wirecontract.trace import load_trace

            snap = load_contract_dict(load_trace(args.trace_file)["contract_snapshot"])
            if args.transport == "serial" and not args.scenario:
                raise ContractValidationError(
                    "Serial replay requires --scenario (one pre-reset scenario at a time)"
                )
            factory, time_mode = _make_transport_factory(args, snap)
            result = replay_trace(
                args.trace_file,
                factory,
                transport_name=args.transport,
                time_mode=time_mode,
                scenario_id=args.scenario,
            )
            print(format_terminal_summary(result))
            if args.trace:
                write_trace(result, args.trace)
                print(f"JSON trace: {args.trace}")
            if args.junit:
                write_junit_xml(result, args.junit)
                print(f"JUnit XML: {args.junit}")
            return result.exit_code

        if args.command == "fuzz":
            if args.cases < 1:
                raise ContractValidationError("--cases must be >= 1")
            contract = load_contract_file(args.contract)
            fres = fuzz_parser(contract, seed=args.seed, cases=args.cases)
            print(
                f"FUZZ {contract.name}: {fres.passed}/{fres.cases} passed, "
                f"{fres.issues_seen} parse issues handled (seed={fres.seed})"
            )
            if args.trace:
                write_trace(fres.to_trace_dict(), args.trace)
                print(f"JSON trace: {args.trace}")
            return fres.exit_code

        parser.error(f"Unknown command: {args.command}")
    except (ContractValidationError, TraceError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except TransportError as exc:
        print(f"TRANSPORT ERROR: {exc}", file=sys.stderr)
        return 3
    return 2
