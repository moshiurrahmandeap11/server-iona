"""Strict order lifecycle transition rules (plan section 16/17)."""

from __future__ import annotations

from app.modules.orders.enums import OrderStatus
from app.modules.orders.exceptions import InvalidOrderTransitionError

ALLOWED_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.PENDING: frozenset({OrderStatus.CONFIRMED, OrderStatus.CANCELLED}),
    OrderStatus.CONFIRMED: frozenset({OrderStatus.PROCESSING, OrderStatus.CANCELLED}),
    OrderStatus.PROCESSING: frozenset({OrderStatus.SHIPPED, OrderStatus.CANCELLED}),
    OrderStatus.SHIPPED: frozenset(
        {
            OrderStatus.DELIVERED,
            OrderStatus.PARTIAL_DELIVERED,
            OrderStatus.RETURNED,
            OrderStatus.ON_HOLD,
        }
    ),
    OrderStatus.ON_HOLD: frozenset({OrderStatus.SHIPPED, OrderStatus.RETURNED}),
    OrderStatus.DELIVERED: frozenset(),
    OrderStatus.PARTIAL_DELIVERED: frozenset(),
    OrderStatus.RETURNED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
}

TERMINAL_STATUSES: frozenset[OrderStatus] = frozenset(
    {
        OrderStatus.DELIVERED,
        OrderStatus.PARTIAL_DELIVERED,
        OrderStatus.RETURNED,
        OrderStatus.CANCELLED,
    }
)


def can_transition(from_status: str | OrderStatus, to_status: str | OrderStatus) -> bool:
    """Return True if transitioning from `from_status` to `to_status` is permitted."""
    try:
        src = OrderStatus(from_status)
        dst = OrderStatus(to_status)
    except ValueError:
        return False
    return dst in ALLOWED_TRANSITIONS.get(src, frozenset())


def assert_valid_transition(from_status: str | OrderStatus, to_status: str | OrderStatus) -> None:
    """Raise InvalidOrderTransitionError when a transition violates the state machine."""
    if not can_transition(from_status, to_status):
        raise InvalidOrderTransitionError(
            f"অর্ডারটি '{from_status}' অবস্থা থেকে '{to_status}' অবস্থায় পরিবর্তন করা যাবে না।",
            details={"from_status": str(from_status), "to_status": str(to_status)},
        )
