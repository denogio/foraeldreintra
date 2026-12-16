"""Exceptions raised by the ForældreIntra client."""

from __future__ import annotations


class ForaeldreIntraError(Exception):
    """Base class for every error raised by this library."""


class CommunicationError(ForaeldreIntraError):
    """The school could not be reached or answered with an unexpected HTTP status."""


class AuthenticationError(ForaeldreIntraError):
    """Logging in failed or the session could not be renewed."""


class InvalidCredentialsError(AuthenticationError):
    """The school rejected the username or password."""


class LayoutError(ForaeldreIntraError):
    """A page did not have the structure the parser expects.

    Raised when SkoleIntra changes its markup. "Not available" and "empty" are
    different things: a module the school does not offer raises
    :class:`NotAvailableError`, while an empty-but-valid page returns ``[]``.
    """


class NotAvailableError(ForaeldreIntraError):
    """The requested module is not enabled for this school or child."""


class PdfSupportMissingError(ForaeldreIntraError):
    """PDF parsing needs the optional ``pdf`` extra: ``pip install foraeldreintra[pdf]``."""
