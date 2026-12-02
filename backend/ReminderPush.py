import os
import logging
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests
from dotenv import dotenv_values


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PUSHOVER_ENDPOINT = "https://api.pushover.net/1/messages.json"
_logger = logging.getLogger(__name__)


def _environment_value(name: str, *aliases: str) -> str | None:
    env_values = dotenv_values(PROJECT_ROOT / ".env")
    for key in (name, *aliases):
        value = os.environ.get(key) or env_values.get(key)
        if value and value.strip():
            return value.strip()
    return None


def pushover_credentials() -> tuple[str | None, str | None]:
    return (
        _environment_value("PushoverAppToken", "PUSHOVER_APP_TOKEN"),
        _environment_value("PushoverUserKey", "PUSHOVER_USER_KEY"),
    )


def pushover_is_configured() -> bool:
    app_token, user_key = pushover_credentials()
    return bool(app_token and user_key)


def send_pushover_notification(
    reminder: dict[str, Any],
    post=requests.post,
) -> None:
    app_token, user_key = pushover_credentials()
    if not app_token or not user_key:
        raise RuntimeError(
            "Pushover is not configured. Set PushoverAppToken and "
            "PushoverUserKey on the server."
        )
    title = str(reminder.get("title", "")).strip()
    if not title:
        raise ValueError("A reminder needs a title before it can be sent.")

    try:
        response = post(
            PUSHOVER_ENDPOINT,
            data={
                "token": app_token,
                "user": user_key,
                "title": "AIKO reminder",
                "message": title,
            },
            timeout=15,
        )
        response.raise_for_status()
    except requests.RequestException as error:
        raise RuntimeError(
            f"Could not send the reminder through Pushover: {error}"
        ) from error
    try:
        result = response.json()
    except ValueError as error:
        raise RuntimeError("Pushover returned an invalid response.") from error
    if not isinstance(result, dict) or result.get("status") != 1:
        errors = result.get("errors", []) if isinstance(result, dict) else []
        detail = "; ".join(str(item) for item in errors if item)
        raise RuntimeError(detail or "Pushover rejected the reminder notification.")


def sync_reminder_to_server(
    reminder: dict[str, Any],
    post=requests.post,
) -> bool:
    api_url = _environment_value("AIKO_API_URL")
    api_token = _environment_value("AIKO_API_TOKEN")
    if not api_url and not api_token:
        return False
    if not api_url or not api_token:
        raise RuntimeError(
            "Cloud reminder sync needs both AIKO_API_URL and AIKO_API_TOKEN "
            "in the local .env file."
        )

    endpoint = urljoin(f"{api_url.rstrip('/')}/", "v1/reminders")
    try:
        response = post(
            endpoint,
            headers={"X-AIKO-API-Key": api_token},
            json={
                "title": str(reminder["title"]),
                "due_at": str(reminder["due_at"]),
            },
            timeout=15,
        )
        response.raise_for_status()
    except requests.RequestException as error:
        raise RuntimeError(
            f"Could not sync the reminder to AIKO's cloud service: {error}"
        ) from error
    try:
        result = response.json()
    except ValueError as error:
        raise RuntimeError("AIKO's reminder server returned an invalid response.") from error
    if not isinstance(result, dict) or not result.get("id"):
        raise RuntimeError("AIKO's reminder server did not confirm the saved reminder.")
    return True


def deliver_due_push_reminders_once(
    send=send_pushover_notification,
) -> int:
    from backend.Reminders import ListDuePushReminders, MarkReminderPushNotified

    delivered = 0
    for reminder in ListDuePushReminders():
        reminder_id = str(reminder.get("id", ""))
        try:
            send(reminder)
        except Exception:
            _logger.exception(
                "Could not deliver iPhone reminder notification (reminder id %s).",
                reminder_id or "unknown",
            )
            continue
        if not MarkReminderPushNotified(reminder_id):
            _logger.error(
                "Pushover sent reminder %s, but its delivery status could not be saved.",
                reminder_id or "unknown",
            )
            continue
        delivered += 1
    return delivered
