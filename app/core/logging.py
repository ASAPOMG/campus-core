import logging
import re


PUBLIC_SESSION_PATH = re.compile(r"(/evaluar/s/)[^/\s?]+")
PRIVATE_COMMENTS_PATH = re.compile(r"(/admin/evaluaciones/comentarios)[^\s]*")


class PublicSessionTokenFilter(logging.Filter):
    """Prevents short-lived public access tokens from reaching access logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not isinstance(record.args, tuple) or len(record.args) < 3:
            return True
        args = list(record.args)
        args[2] = PUBLIC_SESSION_PATH.sub(r"\1[redacted]", str(args[2]))
        args[2] = PRIVATE_COMMENTS_PATH.sub(r"\1[redacted]", args[2])
        record.args = tuple(args)
        return True


def configure_access_log_privacy() -> None:
    access_logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(log_filter, PublicSessionTokenFilter) for log_filter in access_logger.filters):
        access_logger.addFilter(PublicSessionTokenFilter())
