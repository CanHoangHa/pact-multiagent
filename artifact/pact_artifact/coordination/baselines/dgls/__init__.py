"""Clean-room Distributed Guided Local Search baseline.

The implementation is derived from the published DGLS algorithm.  The public
author repository was consulted only as a behavioural reference and is not
vendored (no reuse licence was published).
"""

from .config import DGLSConfig
from .factorization import DGLSStaticFactors, clear_static_cache, static_factors
from .solver import DGLSSolver

__all__ = ["DGLSConfig", "DGLSStaticFactors", "DGLSSolver", "clear_static_cache", "static_factors"]
