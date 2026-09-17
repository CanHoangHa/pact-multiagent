"""Congestion-only sequential allocation in the declared task order."""

from .greedy_common import SequentialGreedy


class FixedOrderGreedy(SequentialGreedy):
    """Place tasks in the manifest-declared order using congestion increments."""

    prices_conflict = False

    @property
    def name(self) -> str:
        return "fixed_order_greedy"
