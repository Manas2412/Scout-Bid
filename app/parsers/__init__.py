"""HTML parsers, one per source.

Parsers isolate portal-specific HTML/JSON structure from the connectors. When a
portal changes its layout, only its parser module changes — connector, registry,
and agent are untouched.
"""
