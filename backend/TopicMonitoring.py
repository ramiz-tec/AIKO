import json
import logging
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from xml.etree import ElementTree

import requests


_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_WATCHES_PATH = _PROJECT_ROOT / "Data" / "TopicWatches.json"
_FEED_URL = "https://news.google.com/rss/search"
_MAX_WATCHES = 10
_WATCH_DAYS = 30
_MAX_STORY_IDS = 200
_MAX_STORIES_PER_TOPIC = 10
_WATCH_LOCK = threading.Lock()
_LOGGER = logging.getLogger(__name__)
_TOPIC_PATTERNS = (
    re.compile(
        r"\b(?:latest|current|breaking|recent)\s+(?:news\s+)?"
        r"(?:on|about|for|with|in)?\s*(.+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:updates?|developments?|news|status|score|price|forecast|"
        r"weather|changes?)\s+(?:on|about|for|with|in|of)\s+(.+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:what(?:'s| is) happening with|what happened to|"
        r"how is)\s+(.+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:search\s+(?:the\s+)?(?:web|internet|online)\s+for|"
        r"look up|research)\s+(.+)",
        re.IGNORECASE,
    ),
)
_TRAILING_CLAUSE = re.compile(
    r"\s+(?:and|but|because|so|while)\s+.+$",
    re.IGNORECASE,
)
_VOLATILE_TERMS = re.compile(
    r"\b(?:news|price|stock|market|weather|forecast|score|election|"
    r"policy|court|release|update|developments?|changes?|status|"
    r"conflict|war|strike|outage|earthquake|storm|fire|attack|"
    r"ceasefire|happening|happened)\b",
    re.IGNORECASE,
)
_NON_TOPICS = {"hello", "hi"}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_topic(topic: str) -> str:
    return " ".join(topic.split()).strip(" \t\r\n.,!?;:")


def _extract_volatile_topic(message: str) -> str | None:
    text = _normalize_topic(message)
    if not text:
        return None

    for index, pattern in enumerate(_TOPIC_PATTERNS):
        if index == len(_TOPIC_PATTERNS) - 1 and not _VOLATILE_TERMS.search(text):
            continue
        match = pattern.search(text)
        if not match:
            continue
        topic = _TRAILING_CLAUSE.split(match.group(1), maxsplit=1)[0]
        topic = _normalize_topic(topic)
        if (
            topic
            and topic.casefold() not in _NON_TOPICS
            and not re.search(r"\b(?:my|your|our)\b", topic, re.IGNORECASE)
        ):
            return topic[:160]
    return None


def _read_watches() -> list[dict]:
    if not _WATCHES_PATH.exists():
        return []
    try:
        data = json.loads(_WATCHES_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Could not read {_WATCHES_PATH.name}: {error}") from error
    if not isinstance(data, dict) or data.get("version") != 1:
        raise RuntimeError(f"{_WATCHES_PATH.name} has an unsupported format.")
    watches = data.get("watches")
    if not isinstance(watches, list) or any(
        not isinstance(watch, dict)
        or not isinstance(watch.get("topic"), str)
        or not isinstance(watch.get("expires_at"), str)
        or not isinstance(watch.get("seen_ids"), list)
        or any(not isinstance(story_id, str) for story_id in watch["seen_ids"])
        or not isinstance(watch.get("initialized"), bool)
        for watch in watches
    ):
        raise RuntimeError(f"{_WATCHES_PATH.name} contains invalid topic watches.")
    if len(watches) > _MAX_WATCHES:
        raise RuntimeError(
            f"{_WATCHES_PATH.name} contains more than {_MAX_WATCHES} active watches."
        )
    return watches


def _write_watches(watches: list[dict]) -> None:
    _WATCHES_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = _WATCHES_PATH.with_suffix(".json.tmp")
    temporary_path.write_text(
        json.dumps({"version": 1, "watches": watches}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporary_path.replace(_WATCHES_PATH)


def _remove_expired(watches: list[dict], now: datetime) -> list[dict]:
    retained = []
    for watch in watches:
        try:
            expires_at = datetime.fromisoformat(watch["expires_at"])
        except ValueError as error:
            raise RuntimeError(
                f"{_WATCHES_PATH.name} contains an invalid expiry time."
            ) from error
        if expires_at.tzinfo is None:
            raise RuntimeError(f"{_WATCHES_PATH.name} contains a timezone-free expiry.")
        if expires_at > now:
            retained.append(watch)
    return retained


def add_watch_from_message(message: str) -> dict[str, str]:
    topic = _extract_volatile_topic(message)
    if topic is None:
        return {"status": "ignored", "topic": ""}

    now = _utc_now()
    normalized_topic = topic.casefold()
    with _WATCH_LOCK:
        watches = _remove_expired(_read_watches(), now)
        if any(watch["topic"].casefold() == normalized_topic for watch in watches):
            _write_watches(watches)
            return {"status": "existing", "topic": topic}
        if len(watches) >= _MAX_WATCHES:
            _write_watches(watches)
            return {"status": "capacity", "topic": topic}
        watches.append({
            "topic": topic,
            "created_at": now.isoformat(),
            "expires_at": (now + timedelta(days=_WATCH_DAYS)).isoformat(),
            "seen_ids": [],
            "initialized": False,
        })
        _write_watches(watches)
    return {"status": "added", "topic": topic}


def fetch_topic_news(topic: str, timeout: float = 10.0) -> list[dict[str, str]]:
    params = urlencode({
        "q": f'"{topic}" when:1d',
        "hl": "en-US",
        "gl": "US",
        "ceid": "US:en",
    })
    try:
        response = requests.get(
            f"{_FEED_URL}?{params}",
            timeout=timeout,
            headers={"User-Agent": "AIKO/1.0 topic-monitor"},
        )
    except requests.RequestException as error:
        raise RuntimeError(f"Could not reach the topic news feed: {error}") from error
    response.raise_for_status()
    try:
        root = ElementTree.fromstring(response.content)
    except ElementTree.ParseError as error:
        raise RuntimeError("The topic news feed returned invalid XML.") from error

    stories = []
    for item in root.findall("./channel/item")[:_MAX_STORIES_PER_TOPIC]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        story_id = (item.findtext("guid") or link or title).strip()
        if title and story_id:
            stories.append({
                "id": story_id,
                "title": title,
                "link": link,
            })
    return stories


def poll_topic_watches() -> tuple[list[dict[str, str]], list[str]]:
    now = _utc_now()
    with _WATCH_LOCK:
        watches = _remove_expired(_read_watches(), now)
        _write_watches(watches)

    notifications = []
    errors = []
    for watch in watches:
        topic = watch["topic"]
        try:
            stories = fetch_topic_news(topic)
        except (OSError, RuntimeError, ValueError, requests.RequestException) as error:
            _LOGGER.warning("Could not check watched topic %r: %s", topic, error)
            errors.append(f"{topic}: {error}")
            continue

        with _WATCH_LOCK:
            current_watches = _remove_expired(_read_watches(), _utc_now())
            current = next(
                (
                    item for item in current_watches
                    if item["topic"].casefold() == topic.casefold()
                ),
                None,
            )
            if current is None:
                _write_watches(current_watches)
                continue
            seen_ids = set(current["seen_ids"])
            if not current["initialized"]:
                current["seen_ids"] = [
                    story["id"] for story in stories
                ][-_MAX_STORY_IDS:]
                current["initialized"] = True
            else:
                new_stories = [
                    story for story in stories if story["id"] not in seen_ids
                ]
                current["seen_ids"] = list(
                    dict.fromkeys(
                        [*current["seen_ids"], *(story["id"] for story in new_stories)]
                    )
                )[-_MAX_STORY_IDS:]
                if new_stories:
                    notifications.append({
                        "topic": topic,
                        "titles": "\n".join(
                            story["title"] for story in new_stories[:3]
                        ),
                        "links": "\n".join(
                            story["link"] for story in new_stories[:3]
                            if story["link"]
                        ),
                    })
            _write_watches(current_watches)
    return notifications, errors
