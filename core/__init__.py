"""Core package with lazy attribute loading to keep CLI startup fast."""
import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .config import ConfigManager
    from .engine import HighThroughputEngine
    from .media import MediaMaestro
    from .resilience import (
        AdaptiveNetworkManager,
        ResilientProxyPool,
        SessionCheckpointLedger,
    )

_LAZY_EXPORTS: dict[str, str] = {
    "ConfigManager": "core.config",
    "HighThroughputEngine": "core.engine",
    "MediaMaestro": "core.media",
    "AdaptiveNetworkManager": "core.resilience",
    "ResilientProxyPool": "core.resilience",
    "SessionCheckpointLedger": "core.resilience",
}


def __getattr__(name: str) -> Any:
    mod_name = _LAZY_EXPORTS.get(name)
    if mod_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod = importlib.import_module(mod_name)
    value = getattr(mod, name)
    globals()[name] = value
    return value


__all__ = [
    "AdaptiveNetworkManager",
    "ConfigManager",
    "HighThroughputEngine",
    "MediaMaestro",
    "ResilientProxyPool",
    "SessionCheckpointLedger",
]
