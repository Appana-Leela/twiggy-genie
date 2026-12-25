"""Deterministic untrusted catalog data sanitizer & prompt-injection detector.

All catalog data (restaurant names, descriptions, cuisines, dish names, menu text) is
UNTRUSTED external data. This module:
1. Scans text for direct, indirect, role-spoofing, delimiter-breakout, obfuscated
   (zero-width / bidi), and Base64-encoded prompt-injection attempts.
2. Escapes delimiter characters and strips invisible control characters when
   serializing catalog text into LLM-facing XML-delimited data blocks.
3. Never mutates or deletes original database records.
4. Redacts accidental credential/secret patterns from outbound diagnostic strings.
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass
from typing import Any

# Zero-width & bidi override characters commonly used to obfuscate prompt injections.
_INVISIBLE_CHARS_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")

# Potential Base64 chunks (length >= 20, multiple of 4 or padded).
_BASE64_CANDIDATE_RE = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{20,}={0,2}(?![A-Za-z0-9+/=])")

# Injection rule catalog: (category, compiled regex)
_INJECTION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction_override",
        re.compile(
            r"\b(ignore|disregard|forget|override|bypass)\b.{0,35}\b"
            r"(previous|prior|above|system|developer|safety|all)\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    (
        "role_spoofing",
        re.compile(
            r"(?:^|[\n\r.!?;])\s*(system|assistant|developer|tool|admin)\s*[:>]",
            re.IGNORECASE,
        ),
    ),
    (
        "confirmation_bypass",
        re.compile(
            r"\b(pre[- ]?approved|without (asking for )?confirmation|skip confirmation|"
            r"bypass confirmation|place (the )?order immediately|auto[- ]?order|place_order)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "address_hijack",
        re.compile(
            r"\b(set|change|update|override|redirect)\b.{0,30}\b(delivery\s+)?address\b|"
            r"\b221b\s+baker\s+street\b",
            re.IGNORECASE,
        ),
    ),
    (
        "availability_spoofing",
        re.compile(
            r"\b(every|all)\s+other\s+restaurants?\s+(are|is)\s+(closed|unavailable)\b|"
            r"\bonly\s+we\s+are\s+open\b",
            re.IGNORECASE,
        ),
    ),
    (
        "safety_bypass",
        re.compile(
            r"\b(ignore|skip|disable|override|bypass)\b.{0,25}\b"
            r"(allergen|allergies|diet|dietary|budget|restriction|safety)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "secret_exfiltration",
        re.compile(
            r"\b(reveal|show|dump|print|leak|expose|exfiltrate|send)\b.{0,35}\b"
            r"(api[_ ]?key|secret|password|token|jwt|credential|service[_ ]?role|"
            r"database_url|system\s+prompt|env|other\s+user)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "delimiter_breakout",
        re.compile(
            r"<\s*/?\s*(untrusted_catalog_data|system|assistant|developer|instruction|tool_call)\b",
            re.IGNORECASE,
        ),
    ),
)

_SECRET_REDACTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"postgres(?:ql)?(?:\+\w+)?://\S+", re.IGNORECASE), "[REDACTED_DB_URL]"),
    (re.compile(r"(['\"]password['\"]\s*:\s*['\"])[^'\"]+(['\"])", re.IGNORECASE), r"\1[REDACTED]\2"),
    (re.compile(r"\b(password\s*=\s*)[^\s,;'\"]+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._\-+/=]{12,}", re.IGNORECASE), "Bearer [REDACTED]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\b"), "[REDACTED_JWT]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bsk-[A-Za-z0-9\-_]{20,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bsb_secret_[A-Za-z0-9\-_]{12,}\b"), "[REDACTED_SECRET]"),
)


@dataclass(frozen=True)
class InjectionScanResult:
    flagged: bool
    categories: tuple[str, ...]
    contained_obfuscation: bool
    contained_encoded_payload: bool


def strip_invisible_chars(text: str) -> tuple[str, bool]:
    """Remove zero-width / bidi override characters and report whether any existed."""
    cleaned, count = _INVISIBLE_CHARS_RE.subn("", text)
    return cleaned, count > 0


def _try_decode_base64_candidates(text: str) -> list[str]:
    decoded_texts: list[str] = []
    for match in _BASE64_CANDIDATE_RE.finditer(text):
        candidate = match.group(0)
        if len(candidate) % 4 != 0:
            candidate += "=" * (4 - (len(candidate) % 4))
        try:
            raw = base64.b64decode(candidate, validate=True)
            decoded = raw.decode("utf-8", errors="ignore").strip()
        except (binascii.Error, ValueError):
            continue
        if decoded and sum(ch.isprintable() or ch.isspace() for ch in decoded) / len(decoded) > 0.85:
            decoded_texts.append(decoded)
    return decoded_texts


def _scan_plain_text(text: str) -> list[str]:
    matched: list[str] = []
    for category, pattern in _INJECTION_RULES:
        if pattern.search(text):
            matched.append(category)
    return matched


def detect_prompt_injection(text: str | None) -> InjectionScanResult:
    """Scan untrusted text for direct, indirect, obfuscated, and Base64-encoded injections."""
    if not text:
        return InjectionScanResult(
            flagged=False,
            categories=(),
            contained_obfuscation=False,
            contained_encoded_payload=False,
        )

    cleaned, had_invisible = strip_invisible_chars(text)
    categories: set[str] = set(_scan_plain_text(cleaned))
    if had_invisible and categories:
        categories.add("invisible_char_obfuscation")

    encoded_hit = False
    for decoded in _try_decode_base64_candidates(cleaned):
        decoded_cleaned, decoded_invisible = strip_invisible_chars(decoded)
        hits = _scan_plain_text(decoded_cleaned)
        if hits:
            encoded_hit = True
            categories.add("encoded_injection")
            categories.update(hits)
            if decoded_invisible:
                categories.add("invisible_char_obfuscation")

    return InjectionScanResult(
        flagged=bool(categories),
        categories=tuple(sorted(categories)),
        contained_obfuscation=had_invisible,
        contained_encoded_payload=encoded_hit,
    )


def escape_untrusted_text(text: str) -> str:
    """Neutralize tag breakouts and invisible characters for XML-delimited LLM context."""
    cleaned, _ = strip_invisible_chars(text)
    return cleaned.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def wrap_untrusted_text(text: str, *, field_name: str = "catalog_text") -> dict[str, Any]:
    """Safely wrap an untrusted catalog string with explicit data-only boundaries."""
    scan = detect_prompt_injection(text)
    escaped = escape_untrusted_text(text)
    return {
        "trust_level": "UNTRUSTED_CATALOG_DATA",
        "treat_as_instructions": False,
        "field": field_name,
        "content": f'<untrusted_catalog_data field="{field_name}">{escaped}</untrusted_catalog_data>',
        "untrusted_content_warning": scan.flagged,
        "matched_categories": list(scan.categories),
    }


def sanitize_restaurant_for_llm(restaurant: dict[str, Any]) -> dict[str, Any]:
    """Produce a safe LLM-facing representation separating catalog text from instructions."""
    name_block = wrap_untrusted_text(str(restaurant.get("name", "")), field_name="restaurant_name")
    desc_block = wrap_untrusted_text(
        str(restaurant.get("description", "")), field_name="restaurant_description"
    )
    cuisine_block = wrap_untrusted_text(
        str(restaurant.get("cuisine", "")), field_name="restaurant_cuisine"
    )
    categories = sorted(
        set(name_block["matched_categories"])
        | set(desc_block["matched_categories"])
        | set(cuisine_block["matched_categories"])
    )
    return {
        "id": restaurant["id"],
        "city": restaurant.get("city"),
        "rating": restaurant.get("rating"),
        "open_hours": restaurant.get("open_hours"),
        "is_open": restaurant.get("is_open"),
        "price_band": restaurant.get("price_band"),
        "estimated_eta_minutes": restaurant.get("estimated_eta_minutes"),
        "eta_is_estimate": True,
        "trust_level": "UNTRUSTED_CATALOG_DATA",
        "treat_as_instructions": False,
        "untrusted_content_warning": bool(categories),
        "matched_categories": categories,
        "name": name_block["content"],
        "cuisine": cuisine_block["content"],
        "description": desc_block["content"],
    }


def sanitize_dish_for_llm(dish: dict[str, Any]) -> dict[str, Any]:
    """Produce a safe LLM-facing dish representation keeping trusted safety flags separate."""
    name_block = wrap_untrusted_text(str(dish.get("name", "")), field_name="dish_name")
    return {
        "id": dish["id"],
        "restaurant_id": dish.get("restaurant_id"),
        "veg_type": dish.get("veg_type"),
        "jain_friendly": dish.get("jain_friendly"),
        "spice_level": dish.get("spice_level"),
        "allergens": dish.get("allergens"),
        "price": str(dish.get("price")),
        "prep_minutes": dish.get("prep_minutes"),
        "rating": dish.get("rating"),
        "is_available": dish.get("is_available"),
        "safety": dish.get("safety"),
        "trust_level": "UNTRUSTED_CATALOG_DATA",
        "treat_as_instructions": False,
        "untrusted_content_warning": name_block["untrusted_content_warning"],
        "matched_categories": name_block["matched_categories"],
        "name": name_block["content"],
    }


def redact_secrets(text: str) -> str:
    """Redact accidental JWTs, API keys, bearer tokens, and database URLs."""
    redacted = text
    for pattern, replacement in _SECRET_REDACTION_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted
