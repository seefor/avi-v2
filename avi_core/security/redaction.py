"""Redaction of credentials and credential-like text.

Applied to the operator request before it reaches the model or the evidence
store, to everything persisted, and to CLI output. Known secrets (the configured
device password) are removed in their literal, ``repr`` and JSON-escaped forms.
Credential-like text is masked too, because operators paste things they
shouldn't: ``password: X``, ``token=X``, EOS ``secret 0 X`` / ``password 7 X``
forms, and ``Bearer X``.

Known limits (documented in docs/THREAT_MODEL.md): redaction is pattern-based;
it can't recognise a secret it hasn't been told about that appears without a
keyword. If two configured secrets overlap, a fragment of the shorter one can
survive. Secrets shorter than 6 characters are masked only as whole tokens, so
that a short secret can't corrupt ordinary words (e.g. "a" inside "leaf1").

Redaction reduces exposure; it doesn't make storing secrets safe. The design
goal is still that secrets never reach these paths at all.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any

MASK = "***"
_SHORT_SECRET = 6

_BEARER = re.compile(r"(?i)\bbearer\s+\S+")
# Separator is two alternatives, not ``\s*(sep)?\s*``, which takes quadratic time on long whitespace.
# keyword, separator, optional EOS encryption type (0/5/7/8a/9/sha512), value
_ASSIGNMENT = re.compile(
    r"(?i)\b(passwords?|passwd|pwd|secret|token|api[_-]?key|community|authorization)\b"
    r"(\s*(?:is|=|:)\s*|\s*)((?:0|5|7|8a|9|sha512)\s+)?(\S+)"
)


class Redactor:
    """Mask known secrets and credential-like assignments in text and nested data."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        forms: set[str] = set()
        for secret in secrets:
            if secret:
                forms.update({secret, repr(secret)[1:-1], json.dumps(secret)[1:-1]})
        alternatives = []
        # Longest first, in ONE alternation, so a shorter form never splits a longer one.
        for form in sorted(forms, key=len, reverse=True):
            escaped = re.escape(form)
            if len(form) < _SHORT_SECRET:
                escaped = rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])"
            alternatives.append(escaped)
        self._secrets = re.compile("|".join(alternatives)) if alternatives else None

    def text(self, value: str) -> str:
        """Return ``value`` with secrets and credential assignments masked."""
        if self._secrets is not None:
            value = self._secrets.sub(MASK, value)
        value = _BEARER.sub(f"Bearer {MASK}", value)
        return _ASSIGNMENT.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3) or ''}{MASK}", value)

    def data(self, value: Any) -> Any:
        """Recursively redact strings (keys included) inside dicts, lists, and tuples."""
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {self.data(k): self.data(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.data(v) for v in value]
        return value

    def values(self, value: Any) -> Any:
        """Like ``data``, but keep dict keys. Only for structures whose keys AVI wrote.

        A secret that happens to equal a field name must not break the record.
        """
        if isinstance(value, dict):
            return {key: self.values(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.values(item) for item in value]
        return self.data(value)
