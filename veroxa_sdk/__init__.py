"""Veroxa Python SDK — small, typed, httpx-backed client for the Veroxa API."""
from veroxa_sdk.client import (
    AskResult,
    CitationItem,
    VeroxaAPIError,
    VeroxaAuthError,
    VeroxaClient,
    VeroxaNotFoundError,
    VeroxaPermissionError,
    MultiAgentReply,
    ResearchReply,
    TicketResult,
)

__all__ = [
    "AskResult",
    "CitationItem",
    "VeroxaAPIError",
    "VeroxaAuthError",
    "VeroxaClient",
    "VeroxaNotFoundError",
    "VeroxaPermissionError",
    "MultiAgentReply",
    "ResearchReply",
    "TicketResult",
]
