"""Shared exception types for receipts."""

from __future__ import annotations


class ReceiptsError(Exception):
    """Base class for all receipts errors."""


class ProviderConfigError(ReceiptsError):
    """The configured provider is missing something it needs (e.g. an API key).

    The message must always tell the user exactly what to do next.
    """


class ProviderUnavailableError(ReceiptsError):
    """The configured provider exists but cannot be reached right now."""
