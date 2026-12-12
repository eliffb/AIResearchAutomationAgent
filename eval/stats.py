"""Small statistics helpers for the eval harness (no numpy needed)."""

import random
import statistics
from typing import Optional, Sequence


MIN_QUESTIONS = 5


def bootstrap_ci(
    values: Sequence[float], n_boot: int = 2000, seed: int = 0, alpha: float = 0.05
) -> Optional[tuple[float, float, float]]:
    """(mean, low, high): percentile bootstrap over the items of ``values``.

    Pass one value per QUESTION (already averaged over repeats): resampling questions
    is what tells you how far the result depends on which questions were asked.
    Deterministic (seeded). None for fewer than MIN_QUESTIONS values: with 2 or 3 questions
    a bootstrap interval looks precise and means nothing.
    """
    if len(values) < MIN_QUESTIONS:
        return None
    rng = random.Random(seed)  # nosec B311 - seeded bootstrap sampling, not security
    n = len(values)
    means = sorted(statistics.fmean(rng.choices(values, k=n)) for _ in range(n_boot))
    low = means[int((alpha / 2) * n_boot)]
    high = means[min(n_boot - 1, int((1 - alpha / 2) * n_boot))]
    return statistics.fmean(values), low, high


def agreement_and_kappa(a: Sequence[bool], b: Sequence[bool]) -> Optional[tuple[float, Optional[float]]]:
    """(raw agreement, Cohen's kappa) of two judges' verdicts on the same items.

    Kappa corrects agreement for chance; it is None when chance agreement is already 100%
    (both judges said the same single thing for every item), where it is undefined.
    """
    if len(a) != len(b) or not a:
        return None
    n = len(a)
    observed = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    expected = pa * pb + (1 - pa) * (1 - pb)
    kappa = None if expected >= 1 else (observed - expected) / (1 - expected)
    return observed, kappa


def sd_within(groups: Sequence[Sequence[float]]) -> Optional[float]:
    """Mean standard deviation across repeats of the same question (instability)."""
    sds = [statistics.stdev(g) for g in groups if len(g) >= 2]
    return statistics.fmean(sds) if sds else None


def wilson_interval(successes: int, total: int, z: float = 1.96) -> Optional[tuple[float, float]]:
    """95% Wilson score interval for a rate: honest for small samples, never outside 0-1.

    With 12 attacks, "25%" is anywhere from about 9% to 53%: this is what to print next to it.
    """
    if total <= 0:
        return None
    p = successes / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * ((p * (1 - p) / total + z * z / (4 * total * total)) ** 0.5) / denom
    return max(0.0, centre - half), min(1.0, centre + half)
