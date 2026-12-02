import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from backend import ReminderPush, Reminders, api


class ReminderPushTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.reminders_path = Path(self.temporary_directory.name) / "Reminders.json"
        self.path_patch = patch.object(Reminders, "REMINDERS_PATH", self.reminders_path)
        self.path_patch.start()
        self.env_patch = patch.object(ReminderPush, "dotenv_values", return_value={})
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        self.addCleanup(self.path_patch.stop)
        self.addCleanup(self.temporary_directory.cleanup)

    def test_pushover_sends_notification_using_server_credentials(self):
        response = Mock()
        response.json.return_value = {"status": 1}
        post = Mock(return_value=response)

        with patch.dict(
            "os.environ",
            {
                "PushoverAppToken": "app-token",
                "PushoverUserKey": "user-key",
            },
            clear=True,
        ):
            ReminderPush.send_pushover_notification(
                {"title": "Call Sam"},
                post=post,
            )

        post.assert_called_once_with(
            ReminderPush.PUSHOVER_ENDPOINT,
            data={
                "token": "app-token",
                "user": "user-key",
                "title": "AIKO reminder",
                "message": "Call Sam",
            },
            timeout=15,
        )

    def test_due_reminder_is_marked_only_after_push_succeeds(self):
        reminder = Reminders.SaveReminder(
            "Call Sam",
            (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
        )
        send = Mock()

        delivered = ReminderPush.deliver_due_push_reminders_once(send=send)

        self.assertEqual(delivered, 1)
        send.assert_called_once_with(reminder)
        saved = Reminders.ListReminders()[0]
        self.assertTrue(saved["push_notified"])
        self.assertTrue(saved["notified"])
        self.assertEqual(
            ReminderPush.deliver_due_push_reminders_once(send=send),
            0,
        )
        send.assert_called_once()

    def test_failed_push_stays_due_for_retry(self):
        reminder = Reminders.SaveReminder(
            "Call Sam",
            (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
        )
        send = Mock(side_effect=RuntimeError("temporary network failure"))

        self.assertEqual(
            ReminderPush.deliver_due_push_reminders_once(send=send),
            0,
        )
        self.assertFalse(Reminders.ListReminders()[0].get("push_notified", False))
        self.assertEqual(
            [item["id"] for item in Reminders.ListDuePushReminders()],
            [reminder["id"]],
        )

    def test_desktop_sync_uses_configured_aiko_server(self):
        response = Mock()
        response.json.return_value = {"id": "remote-id"}
        post = Mock(return_value=response)
        reminder = {
            "title": "Call Sam",
            "due_at": "2026-11-29T10:00:00-07:00",
        }

        with patch.dict(
            "os.environ",
            {
                "AIKO_API_URL": "https://aiko.example",
                "AIKO_API_TOKEN": "api-token",
            },
            clear=True,
        ):
            synced = ReminderPush.sync_reminder_to_server(reminder, post=post)

        self.assertTrue(synced)
        post.assert_called_once_with(
            "https://aiko.example/v1/reminders",
            headers={"X-AIKO-API-Key": "api-token"},
            json=reminder,
            timeout=15,
        )

    def test_desktop_sync_reports_partial_configuration(self):
        with (
            patch.dict("os.environ", {"AIKO_API_URL": "https://aiko.example"}, clear=True),
            self.assertRaisesRegex(RuntimeError, "both AIKO_API_URL and AIKO_API_TOKEN"),
        ):
            ReminderPush.sync_reminder_to_server({"title": "Call Sam", "due_at": ""})


class ReminderPushApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_api_lifespan_starts_and_stops_push_scheduler(self):
        with (
            patch.object(api, "pushover_credentials", return_value=("app", "user")),
            patch.object(
                api,
                "_reminder_push_loop",
                new_callable=AsyncMock,
            ) as scheduler,
        ):
            async with api.app.router.lifespan_context(api.app):
                await asyncio.sleep(0)
                self.assertIsNotNone(api.app.state.reminder_push_task)

            self.assertIsNone(api.app.state.reminder_push_task)
            self.assertEqual(scheduler.await_count, 1)

    def test_reminder_response_exposes_push_configuration(self):
        reminder = {
            "id": "reminder-id",
            "title": "Call Sam",
            "due_at": "2026-11-29T10:00:00-07:00",
            "notified": False,
        }
        with patch.object(api, "pushover_is_configured", return_value=True):
            response = api._reminder_response(reminder)

        self.assertTrue(response.push_enabled)


if __name__ == "__main__":
    unittest.main()
