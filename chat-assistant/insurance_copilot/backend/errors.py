"""Backend errors. Each surfaces in a tool result as "CODE: message"."""


class BackendError(Exception):
    code = "ERROR"

    def __str__(self) -> str:  # surfaces as "CODE: message" in tool results
        return f"{self.code}: {self.args[0] if self.args else ''}"


class AccessDenied(BackendError):
    code = "ACCESS_DENIED"


class NotFound(BackendError):
    code = "NOT_FOUND"


class InvalidRequest(BackendError):
    code = "INVALID_REQUEST"


class NotPermitted(BackendError):
    code = "NOT_PERMITTED"


class DuplicateRequest(BackendError):
    code = "DUPLICATE_REQUEST"


class ConsentRequired(BackendError):
    code = "CONSENT_REQUIRED"


class VerificationRequired(BackendError):
    code = "VERIFICATION_REQUIRED"


class CustomerNotVerified(BackendError):
    code = "CUSTOMER_NOT_VERIFIED"


class StepFailed(BackendError):
    """A step of a multi-step write failed (an injected fault); see backend/endorsement.py."""

    code = "STEP_FAILED"
