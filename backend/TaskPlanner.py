import re


_REQUEST_FRAME = re.compile(
    r"^(?:please\s+|(?:can|could|would|will)\s+you\s+(?:please\s+)?|"
    r"would you mind\s+|(?:i|we)\s+(?:(?:want|need)\s+(?:you\s+)?to\s+|"
    r"(?:would like|['’]d like)\s+(?:you\s+)?to\s+|wanna\s+)|"
    r"help me\s+)",
    re.IGNORECASE,
)
_QUESTION_START = re.compile(
    r"^(?:how|what|why|when|where|who|which|explain|tell me|"
    r"do you know|should i)\b",
    re.IGNORECASE,
)
_TASK_START = re.compile(
    r"^(?:book|call|send|email|text|message|post|publish|buy|purchase|pay|"
    r"transfer|log\s*in|sign\s*in|download|upload|install|delete|remove|"
    r"organize|sort|change|update|fix|scan|check|manage|set up|configure|"
    r"turn on|turn off|clean|back up|backup|control|unlock|lock|"
    r"turn|open|close|create|make|write|search|find|look up|"
    r"schedule|plan|remind|mute|unmute|increase|decrease)\b",
    re.IGNORECASE,
)

_CAPABILITY_SUMMARY = (
    "- Search the web and summarize current information.\n"
    "- Draft text, messages, emails, and posts, but cannot send or publish them.\n"
    "- Create and manage AIKO workspace projects and supported 3D files.\n"
    "- Create reminders, including cloud-synced reminders for iPhone delivery.\n"
    "- Generate images and open or close supported local apps and browser tabs.\n"
    "- Describe the screen only when explicitly asked, and click only an exact "
    "visible low-impact control.\n"
    "- Adjust system volume and mute state."
)
_PHONE_CAPABILITY_SUMMARY = (
    "- Answer questions and help draft text in chat.\n"
    "- Generate images.\n"
    "- Create and list AIKO reminders, including server-delivered iPhone push "
    "reminders when configured."
)


def build_task_fallback_context(
    query: str,
    platform: str = "desktop",
) -> str | None:
    """Give chat a safe, capability-aware plan for an unhandled task request."""
    normalized = query.strip().strip(" \t\r\n.,!?")
    normalized = _REQUEST_FRAME.sub("", normalized, count=1).strip()
    if not normalized or _QUESTION_START.match(normalized):
        return None
    if re.match(r"^make\s+sense\b", normalized, re.IGNORECASE):
        return None
    if not _TASK_START.match(normalized):
        return None

    lowered = normalized.casefold()
    if re.search(r"\b(?:buy|purchase|pay|payment|checkout|transfer)\b", lowered):
        boundary = (
            "The request involves buying, payment, checkout, or transferring "
            "money. Never initiate or claim to complete a transaction. If useful, "
            "research or compare options and present them for the user to decide."
        )
    elif re.search(
        r"\b(?:log\s*in|login|sign\s*in|password|credentials|account access)\b",
        lowered,
    ):
        boundary = (
            "The request involves account access. Never ask the user to reveal a "
            "password or claim to sign in. Offer safe instructions or open a "
            "relevant public sign-in page only when the user explicitly asks."
        )
    elif re.search(
        r"\b(?:send|email|text|message|post|publish|call|book|reserve)\b",
        lowered,
    ):
        boundary = (
            "The request may contact another person or make an external "
            "commitment. Complete the safe part by drafting the message or "
            "preparing information in chat when possible, but do not send, post, "
            "call, or book anything."
        )
    else:
        boundary = (
            "If the exact action is unavailable, perform the nearest useful "
            "part that can be completed in chat without changing external state. "
            "If a supported tool is clearly relevant, explain that option and "
            "ask one focused question before using it."
        )

    capabilities = (
        _PHONE_CAPABILITY_SUMMARY
        if platform == "phone"
        else _CAPABILITY_SUMMARY
    )
    return (
        "The user is asking for an action that did not match a supported AIKO "
        "tool. First look for a useful, safe partial completion instead of "
        "refusing immediately. Use only these current capabilities:\n"
        f"{capabilities}\n"
        f"{boundary}\n"
        "Be transparent about what you did and did not do. Never claim a tool "
        "was used unless it actually was. Do not access files, screens, accounts, "
        "or devices beyond the user's request. If no useful safe equivalent "
        "exists, state the limitation briefly and offer the nearest supported "
        "next step. Keep the response concise, composed, courteous, and "
        "occasionally lightly witty."
    )
