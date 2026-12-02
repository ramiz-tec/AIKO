import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import ConversationMemory
import main


class ConversationMemoryTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.history_directory = Path(self.temporary_directory.name)
        self.history_patch = patch.object(
            ConversationMemory,
            "_HISTORY_DIR",
            self.history_directory,
        )
        self.history_patch.start()
        self.addCleanup(self.history_patch.stop)
        self.addCleanup(self.temporary_directory.cleanup)

    def _save_conversation(self, name, messages):
        path = self.history_directory / name
        path.write_text(json.dumps(messages), encoding="utf-8")
        return path

    def test_only_explicit_past_conversation_requests_trigger_recall(self):
        self.assertEqual(
            ConversationMemory.extract_conversation_recall_query(
                "What did we discuss about the office chair?"
            ),
            "What did we discuss about the office chair?",
        )
        self.assertIsNotNone(
            ConversationMemory.extract_conversation_recall_query(
                "Can you recall our conversation about the chair?"
            )
        )
        self.assertIsNone(
            ConversationMemory.extract_conversation_recall_query(
                "Please remember to call Sam."
            )
        )

    def test_recall_searches_every_orb_and_returns_matching_exchanges(self):
        self._save_conversation("ChatLog.json", [
            {"role": "user", "content": "What's the latest news about elections?"},
            {"role": "assistant", "content": "We discussed the election results."},
        ])
        self._save_conversation("ChatLog_1.json", [
            {"role": "user", "content": "Can you help me design an office chair?"},
            {"role": "assistant", "content": "We planned a wooden chair with a curved back."},
        ])
        self._save_conversation("ChatLog_2.json", [
            {"role": "user", "content": "What is the weather today?"},
            {"role": "assistant", "content": "It will be sunny."},
        ])

        context = ConversationMemory.find_relevant_conversation_context(
            "What did we discuss about the chair design?"
        )

        self.assertIn("ChatLog_1.json", context)
        self.assertIn("wooden chair with a curved back", context)
        self.assertNotIn("election results", context)

    def test_recall_uses_the_most_recent_orb_when_no_topic_is_named(self):
        self._save_conversation("ChatLog.json", [
            {"role": "user", "content": "We discussed an older project."},
            {"role": "assistant", "content": "The older project used Python."},
        ])
        self._save_conversation("ChatLog_1.json", [
            {"role": "user", "content": "We discussed a recent project."},
            {"role": "assistant", "content": "The recent project used TypeScript."},
        ])

        context = ConversationMemory.find_relevant_conversation_context(
            "What was our last conversation?"
        )

        self.assertIn("recent project used TypeScript", context)
        self.assertNotIn("older project used Python", context)

    def test_recall_returns_no_context_when_no_saved_conversation_matches(self):
        self._save_conversation("ChatLog.json", [
            {"role": "user", "content": "We discussed a wooden chair."},
            {"role": "assistant", "content": "It had a curved back."},
        ])

        self.assertIsNone(
            ConversationMemory.find_relevant_conversation_context(
                "What did we discuss about Mars exploration?"
            )
        )

    def test_main_routes_recall_requests_to_memory_aware_chat(self):
        query = "What did we discuss about the office chair?"
        with (
            patch.object(main, "GetActiveChatLogPath", return_value="chat.json"),
            patch.object(
                main,
                "extract_conversation_recall_query",
                return_value=query,
            ),
            patch.object(
                main,
                "find_relevant_conversation_context",
                return_value="Archived chair discussion.",
            ),
            patch.object(main, "_classify_query") as classify,
            patch.object(main, "should_search_web") as should_search,
            patch.object(main, "build_task_fallback_context") as build_task,
            patch.object(main, "SetAssistantStatus"),
            patch.object(main, "ChatBot", return_value="We planned a chair.") as chat,
            patch.object(main, "append_to_chatlogs"),
            patch.object(
                main,
                "UpdateConversationOrbCategory",
                return_value="design",
            ),
            patch.object(main, "ActivateConversation"),
            patch.object(main, "_speech_response", return_value="We planned a chair."),
            patch.object(main, "_speak_text"),
        ):
            main.MainExecution(query)

        classify.assert_not_called()
        should_search.assert_not_called()
        build_task.assert_not_called()
        chat.assert_called_once()
        self.assertEqual(
            chat.call_args.kwargs["conversation_context"],
            "Archived chair discussion.",
        )


if __name__ == "__main__":
    unittest.main()
