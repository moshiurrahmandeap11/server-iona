"""Domain exceptions for the RBAC module."""

from __future__ import annotations

from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)


class RoleNotFoundError(NotFoundError):
    default_code = "ROLE_NOT_FOUND"
    default_message = "রোলটি পাওয়া যায়নি।"


class RoleAlreadyExistsError(ConflictError):
    default_code = "ROLE_ALREADY_EXISTS"
    default_message = "এই কী দিয়ে ইতিমধ্যে একটি রোল বিদ্যমান আছে।"


class SystemRoleError(BadRequestError):
    default_code = "SYSTEM_ROLE_PROTECTED"
    default_message = "সিস্টেম রোল মুছে ফেলা বা পরিবর্তন করা যাবে না।"


class RoleInUseError(ConflictError):
    default_code = "ROLE_IN_USE"
    default_message = "এই রোলটি এখনো কিছু ব্যবহারকারীর কাছে নির্ধারিত আছে।"


class PermissionNotFoundError(NotFoundError):
    default_code = "PERMISSION_NOT_FOUND"
    default_message = "উল্লিখিত এক বা একাধিক পারমিশন পাওয়া যায়নি।"


class LastSuperAdminError(BadRequestError):
    default_code = "LAST_SUPER_ADMIN"
    default_message = "সিস্টেমে অন্তত একজন সক্রিয় সুপার অ্যাডমিন থাকা আবশ্যক।"


class PrivilegeEscalationError(ForbiddenError):
    default_code = "PRIVILEGE_ESCALATION_DENIED"
    default_message = "আপনার নিজের অনুমতির চেয়ে বেশি অনুমতিযুক্ত রোল বা পারমিশন নির্ধারণ করা যাবে না।"
