from __future__ import annotations

from app.modules.requests.models import RequestItem

ALLOWED_REQUEST_TRANSITIONS: dict[str, set[str]] = {
    "PENDING": {"APPROVED", "REJECTED", "CANCELLED"},
    "APPROVED": {"PARTIALLY_FULFILLED", "FULFILLED", "CLOSED", "CANCELLED"},
    "PARTIALLY_FULFILLED": {"PARTIALLY_FULFILLED", "FULFILLED", "CLOSED"},
    "REJECTED": set(),
    "FULFILLED": set(),
    "CLOSED": set(),
    "CANCELLED": set(),
}


def derive_request_status(items: list[RequestItem]) -> str:
    if all(i.quantity_fulfilled >= i.quantity_requested for i in items):
        return "FULFILLED"
    if any(i.quantity_fulfilled > 0 for i in items):
        return "PARTIALLY_FULFILLED"
    return "APPROVED"
