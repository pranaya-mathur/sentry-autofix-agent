"""Operational failure surface — must escalate, not patch."""

from __future__ import annotations


def connect_billing() -> None:
    raise ConnectionError("payment gateway connection timed out")
