"""Domain exceptions for tracking."""

from __future__ import annotations

from app.core.exceptions import NotFoundError


class TrackingOrderNotFoundError(NotFoundError):
    default_code = "ORDER_NOT_FOUND"
    default_message = "প্রদত্ত অর্ডার নম্বর ও মোবাইল নম্বরের সাথে কোনো অর্ডার মেলেনি।"
