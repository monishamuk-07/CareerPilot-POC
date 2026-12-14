"""Domain errors raised by services and translated to HTTP responses by the API layer."""


class DomainError(Exception):
    """Base class for expected, user-facing business errors."""


class EmailAlreadyRegisteredError(DomainError):
    """The email address belongs to an existing account."""


class InvalidCredentialsError(DomainError):
    """Email or password is wrong. Deliberately does not say which."""


class InactiveUserError(DomainError):
    """The account exists but has been deactivated."""


class CurrentPasswordRequiredError(DomainError):
    """A sensitive change was requested without the current password."""


class IncorrectCurrentPasswordError(DomainError):
    """The supplied current password does not match."""
