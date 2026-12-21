"""The trust rule: words can raise the risk score, but can never lower it."""

import math
from collections.abc import Callable

from tillkeeper.contracts.payment import PaymentRequest


def score_without_lowering(
    score: Callable[[PaymentRequest], float], request: PaymentRequest
) -> float:
    """Score a payment with and without the agent's claims, and keep the higher score.

    This holds for any scoring function, however it was built or trained. The model does not
    have to be trusted to follow the rule.
    """
    results = (score(request.without_claims()), score(request))
    for result in results:
        if math.isnan(result) or not 0 <= result <= 1:
            raise ValueError(f"a risk score must be between 0 and 1, but got {result}")
    return max(results)
