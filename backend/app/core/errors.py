"""Exception hierarchy shared by the backend application."""


class AppError(Exception):
    """Base class for all application errors."""


class ConfigError(AppError):
    """Raised for invalid configuration files or values."""


class EngineError(AppError):
    """Base class for translation engine errors."""


class EngineNotAvailableError(EngineError):
    """Raised when an engine, its backend, or its model is unreachable."""


class TranslationFailedError(EngineError):
    """Raised when a translation request fails after reaching the engine."""
