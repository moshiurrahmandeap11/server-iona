"""Domain exceptions for shipping."""

from __future__ import annotations

from app.core.exceptions import ConflictError, NotFoundError


class ShipmentNotFoundError(NotFoundError):
    default_code = "SHIPMENT_NOT_FOUND"
    default_message = "শিপমেন্ট তথ্যটি পাওয়া যায়নি।"


class ShipmentAlreadyExistsError(ConflictError):
    default_code = "SHIPMENT_ALREADY_EXISTS"
    default_message = "এই অর্ডারের জন্য ইতিমধ্যে একটি শিপমেন্ট তৈরি করা হয়েছে।"
