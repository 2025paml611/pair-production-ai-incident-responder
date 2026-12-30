from __future__ import annotations

import re
from typing import Any

_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "[REDACTED_GOOGLE_API_KEY]"),
    (re.compile(r"sk-[0-9A-Za-z\-_]{16,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1[REDACTED_TOKEN]"),
    (
        re.compile(r"(?i)(password|passwd|pwd|secret|token|api_key)\s*[:=]\s*[^\s,;\"']+"),
        r"\1=[REDACTED]",
    ),
    (re.compile(r"(?i)(postgres(?:ql)?|mysql|mongodb)://[^:\s]+:[^@\s]+@"), r"\1://[REDACTED]@"),
]


def redact_secrets(text: str) -> str:
    """Mask API keys, bearer tokens, passwords, and connection-string credentials."""
    masked = text
    for pattern, replacement in _SECRET_PATTERNS:
        masked = pattern.sub(replacement, masked)
    return masked


def redact_value(value: Any) -> Any:
    """Recursively mask secrets in strings, dicts, and lists."""
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, dict):
        return {str(k): redact_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    return value
