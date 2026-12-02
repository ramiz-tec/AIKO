import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend import chatbot


class ChatbotWebResearchTests(unittest.TestCase):
    def test_explicit_search_uses_conversation_history_without_local_persistence(self):
        query = "Search the web for the latest public report"
        with tempfile.TemporaryDirectory() as temporary_directory:
            log_path = Path(temporary_directory) / "ChatLog.json"
            log_path.write_text(
                json.dumps([{"role": "user", "content": "Earlier question"}]),
                encoding="utf-8",
            )
            search_engine = Mock(return_value="Answer with sources.")
            with (
                patch.object(
                    chatbot,
                    "_get_latest_chatlog_path",
                    return_value=str(log_path),
                ),
                patch.object(chatbot, "append_to_chatlogs"),
                patch.object(chatbot, "RealtimeSearchEngine", search_engine),
            ):
                response = chatbot.ChatBot(query, max_retries=0)

        self.assertEqual(response, "Answer with sources.")
        search_engine.assert_called_once_with(
            query,
            persist=False,
            chat_history=[{"role": "user", "content": "Earlier question"}],
        )


if __name__ == "__main__":
    unittest.main()
