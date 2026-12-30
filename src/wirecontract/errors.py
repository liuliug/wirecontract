"""Structured exception hierarchy aligned with CLI exit codes."""

from __future__ import annotations


class WireContractError(Exception):
    """Base error for all WireContract failures."""


class ContractValidationError(WireContractError):
    """Raised when a YAML contract fails parsing, schema, or semantic checks (exit code 2)."""


class CodecError(WireContractError):
    """Raised when encoding or decoding a message or frame violates contract rules."""


class TransportError(WireContractError):
    """Raised on transport, serial, or subprocess infrastructure errors (exit code 3)."""


class TraceError(WireContractError):
    """Raised when a trace file cannot be parsed or replayed (exit code 2)."""
