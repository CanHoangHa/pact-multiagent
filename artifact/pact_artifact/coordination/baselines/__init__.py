"""Active and deferred established-baseline implementations.

The package is deliberately separate from the frozen ``methods`` registry.  The
confirmatory protocol remains unchanged; only explicitly approved methods are
registered by the extension runner.  Deferred implementations remain available
for isolated unit tests and later review, but are not executable baseline arms.
"""
