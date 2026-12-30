"""Terminal summary formatting and JUnit XML report generation."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from wirecontract.trace import RunResult


def format_terminal_summary(result: RunResult) -> str:
    lines: list[str] = []
    for sc in result.scenarios:
        tag = sc.result.upper()
        detail = _scenario_detail(sc.result, sc.requests, sc.retries, sc.failure)
        lines.append(f"{tag:4s}  {sc.scenario:<22s} {detail}")
    lines.append(
        f"{result.passed_count} passed · {result.failed_count} failed · {result.error_count} error"
    )
    return "\n".join(lines)


def _scenario_detail(status: str, requests: int, retries: int, failure: object | None) -> str:
    if status == "passed":
        retry_note = f", {retries} retry" if retries == 1 else f", {retries} retries"
        return f"{requests} requests{retry_note if retries else ''}"
    if failure is not None and hasattr(failure, "message"):
        return str(failure.message)
    return status


def write_junit_xml(result: RunResult, path: Path | str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    suite = ET.Element(
        "testsuite",
        attrib={
            "name": f"wirecontract.{result.contract_name}",
            "tests": str(len(result.scenarios)),
            "failures": str(result.failed_count),
            "errors": str(result.error_count),
        },
    )
    for sc in result.scenarios:
        case = ET.SubElement(
            suite,
            "testcase",
            attrib={
                "classname": f"wirecontract.{result.contract_name}",
                "name": sc.scenario,
            },
        )
        if sc.result == "failed" and sc.failure is not None:
            fail_el = ET.SubElement(
                case,
                "failure",
                attrib={"type": sc.failure.code, "message": sc.failure.message},
            )
            fail_el.text = sc.failure.message
        elif sc.result == "error" and sc.failure is not None:
            err_el = ET.SubElement(
                case,
                "error",
                attrib={"type": sc.failure.code, "message": sc.failure.message},
            )
            err_el.text = sc.failure.message

    tree = ET.ElementTree(suite)
    ET.indent(tree, space="  ")
    tree.write(target, encoding="utf-8", xml_declaration=True)
