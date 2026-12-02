import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from backend import TopicMonitoring
from frontend.GUI import _classify_query_category
import main


class TopicMonitoringTests(unittest.TestCase):
    def test_only_search_orbs_add_topic_watches(self):
        cases = (
            ("Hello", "general Hello", False, "conversation", False),
            (
                "What's the latest news about AI?",
                "general What's the latest news about AI?",
                True,
                "search",
                True,
            ),
        )
        for query, decision, searches_web, orb_category, should_watch in cases:
            with self.subTest(query=query):
                with (
                    patch.object(main, "GetActiveChatLogPath", return_value="chat.json"),
                    patch.object(main, "_classify_query", return_value=decision),
                    patch.object(main, "should_search_web", return_value=searches_web),
                    patch.object(main, "SetAssistantStatus"),
                    patch.object(main, "append_to_chatlogs"),
                    patch.object(main, "build_task_fallback_context", return_value=None),
                    patch.object(main, "ChatBot", return_value="A response."),
                    patch.object(main, "RealtimeSearchEngine", return_value="A response."),
                    patch.object(
                        main,
                        "UpdateConversationOrbCategory",
                        return_value=orb_category,
                    ),
                    patch.object(main, "ActivateConversation"),
                    patch.object(main, "_speak_text"),
                    patch.object(main, "add_watch_from_message") as add_watch,
                ):
                    main.MainExecution(query)

                self.assertEqual(add_watch.called, should_watch)
                if should_watch:
                    add_watch.assert_called_once_with(query)

    def test_search_orb_category_matches_search_intent_not_google_mentions(self):
        self.assertEqual(
            _classify_query_category("What is Google?", "general"),
            "conversation",
        )
        self.assertEqual(
            _classify_query_category("Search Google for the latest AI news", "google"),
            "search",
        )
        self.assertEqual(
            _classify_query_category(
                "What's the latest news about AI?",
                "realtime",
            ),
            "search",
        )

    def test_watch_is_deduplicated_and_capacity_is_limited(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            watch_path = Path(temporary_directory) / "TopicWatches.json"
            with patch.object(TopicMonitoring, "_WATCHES_PATH", watch_path):
                first = TopicMonitoring.add_watch_from_message(
                    "What's the latest on Bitcoin?"
                )
                duplicate = TopicMonitoring.add_watch_from_message(
                    "What is the latest on bitcoin?"
                )
                self.assertEqual(first["status"], "added")
                self.assertEqual(duplicate["status"], "existing")

                for index in range(9):
                    result = TopicMonitoring.add_watch_from_message(
                        f"Latest on topic {index}"
                    )
                    self.assertEqual(result["status"], "added")

                full = TopicMonitoring.add_watch_from_message(
                    "Latest on another topic"
                )
                self.assertEqual(full["status"], "capacity")
                self.assertEqual(
                    len(json.loads(watch_path.read_text(encoding="utf-8"))["watches"]),
                    10,
                )

    def test_watches_expire_after_thirty_days(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            watch_path = Path(temporary_directory) / "TopicWatches.json"
            created = datetime(2025, 1, 1, tzinfo=timezone.utc)
            with (
                patch.object(TopicMonitoring, "_WATCHES_PATH", watch_path),
                patch.object(TopicMonitoring, "_utc_now", return_value=created),
            ):
                TopicMonitoring.add_watch_from_message("Latest news on the election")
            with (
                patch.object(TopicMonitoring, "_WATCHES_PATH", watch_path),
                patch.object(
                    TopicMonitoring,
                    "_utc_now",
                    return_value=created + timedelta(days=31),
                ),
            ):
                result = TopicMonitoring.add_watch_from_message(
                    "Latest news on a different election"
                )

            self.assertEqual(result["status"], "added")
            watches = json.loads(watch_path.read_text(encoding="utf-8"))["watches"]
            self.assertEqual([watch["topic"] for watch in watches], [
                "a different election"
            ])

    def test_first_poll_sets_baseline_and_only_new_headlines_alert(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            watch_path = Path(temporary_directory) / "TopicWatches.json"
            with patch.object(TopicMonitoring, "_WATCHES_PATH", watch_path):
                TopicMonitoring.add_watch_from_message("Latest news on the election")
                story_one = {"id": "one", "title": "Election update", "link": ""}
                story_two = {"id": "two", "title": "New election result", "link": ""}
                with patch.object(
                    TopicMonitoring,
                    "fetch_topic_news",
                    side_effect=[[story_one], [story_one, story_two]],
                ):
                    baseline, baseline_errors = TopicMonitoring.poll_topic_watches()
                    updates, update_errors = TopicMonitoring.poll_topic_watches()

            self.assertEqual(baseline, [])
            self.assertEqual(baseline_errors, [])
            self.assertEqual(update_errors, [])
            self.assertEqual(len(updates), 1)
            self.assertIn("New election result", updates[0]["titles"])

    def test_nonvolatile_chat_is_not_added_as_a_watch(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            watch_path = Path(temporary_directory) / "TopicWatches.json"
            with patch.object(TopicMonitoring, "_WATCHES_PATH", watch_path):
                result = TopicMonitoring.add_watch_from_message(
                    "Can you help me plan a garden?"
                )
                research_result = TopicMonitoring.add_watch_from_message(
                    "Research the history of the internet"
                )
                personal_result = TopicMonitoring.add_watch_from_message(
                    "What happened to my project?"
                )

            self.assertEqual(result["status"], "ignored")
            self.assertEqual(research_result["status"], "ignored")
            self.assertEqual(personal_result["status"], "ignored")
            self.assertFalse(watch_path.exists())

    def test_greeting_is_not_added_as_a_volatile_topic(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            watch_path = Path(temporary_directory) / "TopicWatches.json"
            with patch.object(TopicMonitoring, "_WATCHES_PATH", watch_path):
                result = TopicMonitoring.add_watch_from_message(
                    "What's the latest news on hello?"
                )

            self.assertEqual(result["status"], "ignored")
            self.assertFalse(watch_path.exists())


if __name__ == "__main__":
    unittest.main()
