"""Confirmatory allocation methods behind one contract (docs/PLAN.md section 6.2)."""

from .independent_choice import IndependentChoice

#: Registry the runner scripts resolve method names through.  A method is usable by the
#: harness only once it appears here, so a half-wired method cannot silently produce a
#: trace.
METHODS = {
    "independent_choice": IndependentChoice,
}

__all__ = ["METHODS", "IndependentChoice"]
