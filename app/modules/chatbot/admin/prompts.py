"""Admin chatbot prompt helpers."""

from __future__ import annotations

from collections.abc import Sequence

from app.modules.chatbot.rules import build_admin_system_prompt, wrap_untrusted_data


def build_admin_turn_prompt(
    *,
    staff_roles: frozenset[str],
    user_message: str,
    tool_observations: Sequence[dict[str, object]] = (),
) -> tuple[str, str]:
    """Return `(system_prompt, user_contents)` for an admin copilot turn."""
    system_prompt = build_admin_system_prompt(staff_roles=staff_roles)
    parts: list[str] = []
    if tool_observations:
        parts.append(wrap_untrusted_data("tool_results", str(list(tool_observations))))
    parts.append(wrap_untrusted_data("staff_message", user_message))
    return system_prompt, "\n\n".join(parts)
