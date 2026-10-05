"""Recorded-response acquisition for MachineLink. No transport or command API."""
from .acquisition import ingest, validate

__all__ = ["ingest", "validate"]
