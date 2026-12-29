"""Source connectors.

Each concrete connector self-registers with the ``ConnectorRegistry`` via a
``@ConnectorRegistry.register(...)`` decorator. The discovery agent triggers
that registration through ``load_builtin_connectors()`` (see ``registry.py``) so
it can enumerate connectors without importing any of them by name.
"""
