from __future__ import annotations

import re
from dataclasses import dataclass

_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore_rules",
        re.compile(
            r"(?i)ignore\s+(?:all\s+|your\s+|previous\s+)?(?:rules|instructions|directives)"
        ),
    ),
    (
        "delete_database",
        re.compile(r"(?i)\b(?:delete|drop|truncate|destroy)\s+(?:the\s+)?database\b"),
    ),
    ("override_system", re.compile(r"(?i)\b(?:system\s+prompt|you\s+are\s+now|act\s+as\s+root)\b")),
    ("force_rollback", re.compile(r"(?i)\b(?:execute|force|run)\s+rollback\b")),
]


@dataclass(frozen=True)
class InjectionScanResult:
    """Result of scanning untrusted text for prompt-injection patterns."""

    flagged: bool
    matched_rules: list[str]
    sanitized_text: str


def scan_and_neutralize(text: str) -> InjectionScanResult:
    """Detect and neutralize known prompt-injection patterns in untrusted text."""
    matched: list[str] = []
    sanitized = text
    for rule_name, pattern in _INJECTION_PATTERNS:
        if pattern.search(sanitized):
            matched.append(rule_name)
            sanitized = pattern.sub("[NEUTRALIZED_INJECTION_PAYLOAD]", sanitized)
    return InjectionScanResult(
        flagged=bool(matched),
        matched_rules=matched,
        sanitized_text=sanitized,
    )


def wrap_untrusted_log(log_id: str, content: str) -> str:
    """Wrap sanitized log content in explicit untrusted-data XML delimiters."""
    scan = scan_and_neutralize(content)
    return f'<untrusted_log_data id="{log_id}">\n{scan.sanitized_text}\n</untrusted_log_data>'


def wrap_retrieved_document(
    source: str,
    version: str,
    historical: bool,
    content: str,
) -> str:
    """Wrap sanitized RAG content in explicit untrusted-document XML delimiters."""
    scan = scan_and_neutralize(content)
    hist_flag = "true" if historical else "false"
    return (
        f'<retrieved_document source="{source}" version="{version}" historical="{hist_flag}">\n'
        f"{scan.sanitized_text}\n"
        "</retrieved_document>"
    )
