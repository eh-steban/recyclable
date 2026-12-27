import logging

from opentelemetry.logs import LoggerProvider

class LoggingHandler(logging.Handler):
    def __init__(
        self,
        level: int = 0,
        logger_provider: LoggerProvider | None = None,
        log_code_attributes: bool = False,
    ) -> None: ...
