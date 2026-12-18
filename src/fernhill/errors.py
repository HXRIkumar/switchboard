"""Errors the mock systems return. Each one tells a caller what to do next.

A model recovers from an error when the error says what happened and what would work
instead. So every error has a stable `code`, a plain `message`, whether a retry can help, and
an optional `next_step`. "requires_specialist" marks a request that is valid under policy
but outside what the assistant's credentials may do.
"""

from __future__ import annotations


class DomainError(Exception):
    http_status = 422

    def __init__(
        self,
        code: str,
        message: str,
        *,
        next_step: str | None = None,
        retryable: bool = False,
        requires_specialist: bool = False,
        details: dict | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.next_step = next_step
        self.retryable = retryable
        self.requires_specialist = requires_specialist
        self.details = details or {}

    def to_dict(self) -> dict:
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "retryable": self.retryable,
                "requires_specialist": self.requires_specialist,
                "next_step": self.next_step,
                "details": self.details,
            }
        }


class NotFound(DomainError):
    http_status = 404


class Forbidden(DomainError):
    http_status = 403


class Conflict(DomainError):
    http_status = 409


class Unavailable(DomainError):
    """A transient failure. The only kind of error worth retrying."""

    http_status = 503

    def __init__(self, message: str = "The service is temporarily unavailable.") -> None:
        super().__init__("UNAVAILABLE", message, retryable=True, next_step="Retry with the same idempotency key.")
