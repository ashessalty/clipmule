class ResolverError(Exception):
    """User-facing resolver failure with a stable error code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


INVALID_URL = "invalid_url"
NOT_SUPPORTED = "not_supported"
NOT_FOUND = "not_found"
NO_MEDIA = "no_media"
PRIVATE = "private"
UPSTREAM_ERROR = "upstream_error"
TOO_LARGE = "too_large"
RATE_LIMITED = "rate_limited"
LIVE = "live"
