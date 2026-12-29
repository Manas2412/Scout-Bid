"""Connector registry.

Concrete connectors self-register with a decorator::

    @ConnectorRegistry.register("GeM")
    class GemConnector(BaseConnector): ...

The discovery agent asks the registry to instantiate every registered connector,
so adding a new portal means adding a connector module — nothing in the agent,
services, or API changes.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable

from app.connectors.base import BaseConnector
from app.core.config import Settings
from app.core.logging import get_logger
from app.services.normalizer import NormalizerService

logger = get_logger(__name__)

# Modules that define built-in connectors; imported to trigger registration.
_BUILTIN_CONNECTOR_MODULES = (
    "app.connectors.gem",
    "app.connectors.cppp",
)


class ConnectorRegistry:
    """Class-level registry mapping source name → connector class."""

    _registry: dict[str, type[BaseConnector]] = {}

    @classmethod
    def register(
        cls, name: str
    ) -> Callable[[type[BaseConnector]], type[BaseConnector]]:
        """Decorator registering a connector class under ``name``."""

        def decorator(connector_cls: type[BaseConnector]) -> type[BaseConnector]:
            if name in cls._registry:
                raise ValueError(f"connector already registered: {name}")
            cls._registry[name] = connector_cls
            logger.info("connector registered", extra={"source": name})
            return connector_cls

        return decorator

    @classmethod
    def names(cls) -> list[str]:
        """Return the sorted names of all registered connectors."""
        return sorted(cls._registry)

    @classmethod
    def create_all(
        cls, settings: Settings, normalizer: NormalizerService
    ) -> list[BaseConnector]:
        """Instantiate every registered connector with injected dependencies."""
        return [
            connector_cls(settings, normalizer)
            for connector_cls in cls._registry.values()
        ]

    @classmethod
    def clear(cls) -> None:
        """Remove all registrations (used by tests)."""
        cls._registry.clear()


def load_builtin_connectors() -> None:
    """Import built-in connector modules so they register themselves."""
    for module_name in _BUILTIN_CONNECTOR_MODULES:
        importlib.import_module(module_name)
