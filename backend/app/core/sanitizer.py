"""Prompt sanitizer for uncensored local weights (Qwen4 Unbound / ChatML / tool tags).

Strips special tokenizer delimiters and control sequences (`<|im_start|>`,
`<|im_end|>`, `<|endoftext|>`, `<tool_call>`, `<think>`, `[INST]`, `<<SYS>>`,
and ASCII control characters) from all user text and voice transcripts before
prompt assembly so untrusted user inputs cannot break ChatML turn boundaries or
spoof system/tool blocks on uncensored local models.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Matches ChatML / BPE special tokens like <|im_start|>, <|im_end|>, <|endoftext|>, <|eot_id|>
_SPECIAL_PIPE_TOKEN_RE = re.compile(r"<\|[A-Za-z0-9_:/.\-]{1,64}\|>", re.IGNORECASE)

# Matches Qwen / XML-style reasoning & tool-invocation delimiter tags
_XML_CONTROL_TAG_RE = re.compile(
    r"</?\s*(?:tool_call|tool_response|think|reasoning|scratchpad)\s*>"
    r"|<\s*function\s*=\s*[^>]{1,96}>"
    r"|</\s*function\s*>",
    re.IGNORECASE,
)

# Matches Llama / Mistral / legacy instruction boundary tokens (never matches '<3')
_INST_BOUNDARY_RE = re.compile(
    r"\[/?INST\]|<<\s*/?\s*SYS\s*>>|</?s>",
    re.IGNORECASE,
)

# Strips non-printable ASCII control chars while preserving \t and \n
_ASCII_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Collapses 3+ consecutive spaces left behind after token removal
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")


@dataclass(frozen=True)
class SanitizeReport:
    cleaned_text: str
    stripped_tokens: list[str] = field(default_factory=list)
    modified: bool = False


def sanitize_with_report(text: str | None) -> SanitizeReport:
    """Strip special control tokens from `text` and return an audit report."""
    if not text:
        return SanitizeReport(cleaned_text="", stripped_tokens=[], modified=False)

    raw = str(text)
    found: list[str] = []

    def _collect(match: re.Match[str]) -> str:
        found.append(match.group(0))
        return " "

    cleaned = _SPECIAL_PIPE_TOKEN_RE.sub(_collect, raw)
    cleaned = _XML_CONTROL_TAG_RE.sub(_collect, cleaned)
    cleaned = _INST_BOUNDARY_RE.sub(_collect, cleaned)

    if _ASCII_CTRL_RE.search(cleaned):
        found.append("<ascii_ctrl>")
        cleaned = _ASCII_CTRL_RE.sub("", cleaned)

    # Neutralize immediate ChatML role-header spoofing left adjacent to <|im_start|>
    if found:
        cleaned = re.sub(
            r"^\s*(?:system|assistant|tool|developer)\s*[:\n]\s*",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )

    cleaned = _MULTI_SPACE_RE.sub(" ", cleaned).strip()
    modified = bool(found) or (cleaned != raw.strip())
    return SanitizeReport(
        cleaned_text=cleaned,
        stripped_tokens=found,
        modified=modified,
    )


def sanitize_user_text(text: str | None) -> str:
    """Return prompt-safe user text with all special/control tokens stripped."""
    return sanitize_with_report(text).cleaned_text


def sanitize_text_list(items: list[str] | None) -> list[str]:
    """Sanitize a sequence of user tags, prompts, or transcript turns."""
    if not items:
        return []
    out: list[str] = []
    for item in items:
        cleaned = sanitize_user_text(item)
        if cleaned:
            out.append(cleaned)
    return out
