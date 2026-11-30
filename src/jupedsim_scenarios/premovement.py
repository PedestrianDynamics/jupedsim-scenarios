"""Pre-movement time sampling.

Distributions follow DOI 10.1016/j.firesaf.2018.12.009. Parameters ``a`` and
``b`` mean: gamma shape and scale; lognormal mu and sigma of the underlying
normal; weibull scale and shape; uniform minimum and maximum (seconds).
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

_SAMPLERS: dict[str, Callable[[np.random.Generator, float, float, int], np.ndarray]] = {
    "gamma": lambda rng, a, b, n: rng.gamma(a, b, n),
    "lognormal": lambda rng, a, b, n: rng.lognormal(a, b, n),
    "weibull": lambda rng, a, b, n: a * rng.weibull(b, n),
    "uniform": lambda rng, a, b, n: rng.uniform(a, b, n),
}


def sample_premovement(distribution: str, a: float, b: float, n: int, seed: int) -> list[float]:
    """Draw ``n`` pre-movement times in seconds."""
    sampler = _SAMPLERS.get(distribution)
    if sampler is None:
        raise ValueError(
            f"Unknown premovement distribution: {distribution}. Must be one of: {list(_SAMPLERS)}"
        )
    rng = np.random.default_rng(seed)
    return [float(t) for t in sampler(rng, a, b, n)]
