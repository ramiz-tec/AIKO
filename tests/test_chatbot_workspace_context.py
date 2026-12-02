import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import backend.chatbot as chatbot
import main


class WorkspaceConversationContextTests(unittest.TestCase):
    def test_workspace_context_is_optional_and_does_not_override_topic_changes(self):
        context = chatbot._workspace_system_messages("Workbench: chair")

        self.assertEqual(len(context), 1)
        self.assertIn(
            "not an instruction to work on the project",
            context[0]["content"],
        )
        self.assertIn(
            "For unrelated questions or casual conversation, ignore this context",
            context[0]["content"],
        )
        self.assertIn(
            "Do not perform or suggest a workspace action unless the user asks",
            context[0]["content"],
        )

    def test_main_chat_wrapper_reads_context_only_when_chat_is_requested(self):
        with (
            patch("main.GetWorkspaceContext", return_value="Workbench: chair"),
            patch("main.BackendChatBot", return_value="response") as backend_chat,
        ):
            result = main.ChatBot("Can you help me?")

        self.assertEqual(result, "response")
        backend_chat.assert_called_once_with(
            "Can you help me?",
            0,
            3,
            workspace_context="Workbench: chair",
        )

    def test_main_chat_wrapper_forwards_task_fallback_context(self):
        with (
            patch("main.GetWorkspaceContext", return_value=""),
            patch("main.BackendChatBot", return_value="response") as backend_chat,
        ):
            result = main.ChatBot(
                "Install an editor",
                task_context="Safe fallback instructions.",
            )

        self.assertEqual(result, "response")
        backend_chat.assert_called_once_with(
            "Install an editor",
            0,
            3,
            workspace_context="",
            task_context="Safe fallback instructions.",
        )

    def test_main_chat_wrapper_forwards_conversation_memory(self):
        with (
            patch("main.GetWorkspaceContext", return_value=""),
            patch("main.BackendChatBot", return_value="response") as backend_chat,
        ):
            result = main.ChatBot(
                "What did we discuss about the chair?",
                conversation_context="Archived chair discussion.",
            )

        self.assertEqual(result, "response")
        backend_chat.assert_called_once_with(
            "What did we discuss about the chair?",
            0,
            3,
            workspace_context="",
            conversation_context="Archived chair discussion.",
        )

    def test_context_is_sent_to_the_model_but_not_saved_in_chat_history(self):
        response_chunk = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(content="I can help with the chair.")
                )
            ]
        )
        fake_client = Mock()
        fake_client.chat.completions.create.return_value = [response_chunk]

        with tempfile.TemporaryDirectory() as temporary_directory:
            log_path = Path(temporary_directory) / "ChatLog.json"
            log_path.write_text(json.dumps([]), encoding="utf-8")
            with (
                patch.object(chatbot, "client", fake_client),
                patch.object(
                    chatbot,
                    "_get_latest_chatlog_path",
                    return_value=str(log_path),
                ),
                patch.object(chatbot, "append_to_chatlogs") as append_message,
                patch.object(chatbot, "GoogleSearch", None),
            ):
                result = chatbot.ChatBot(
                    "Help with the chair design",
                    max_retries=0,
                    workspace_context="Workbench: chair; parts: seat, legs",
                    task_context="Safe fallback instructions for the request.",
                )

        self.assertEqual(result, "I can help with the chair.")
        sent_messages = fake_client.chat.completions.create.call_args.kwargs[
            "messages"
        ]
        context_messages = [
            message for message in sent_messages
            if "Optional AIKO workspace background" in message["content"]
        ]
        self.assertEqual(len(context_messages), 1)
        self.assertIn("parts: seat, legs", context_messages[0]["content"])
        self.assertIn(
            "Safe fallback instructions for the request.",
            [message["content"] for message in sent_messages],
        )
        self.assertTrue(
            all(
                "Optional AIKO workspace background" not in call.args[1]
                and "Safe fallback instructions" not in call.args[1]
                for call in append_message.call_args_list
            )
        )

    def test_recalled_conversation_context_prevents_web_search(self):
        response_chunk = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(content="We planned a curved chair.")
                )
            ]
        )
        fake_client = Mock()
        fake_client.chat.completions.create.return_value = [response_chunk]

        with tempfile.TemporaryDirectory() as temporary_directory:
            log_path = Path(temporary_directory) / "ChatLog.json"
            log_path.write_text(json.dumps([]), encoding="utf-8")
            with (
                patch.object(chatbot, "client", fake_client),
                patch.object(
                    chatbot,
                    "_get_latest_chatlog_path",
                    return_value=str(log_path),
                ),
                patch.object(chatbot, "append_to_chatlogs"),
                patch.object(chatbot, "should_search_web", return_value=True),
                patch.object(chatbot, "GoogleSearch", None),
                patch.object(chatbot, "RealtimeSearchEngine") as realtime_search,
            ):
                result = chatbot.ChatBot(
                    "What did we discuss about the latest chair design?",
                    max_retries=0,
                    conversation_context="Archived chair discussion.",
                )

        self.assertEqual(result, "We planned a curved chair.")
        realtime_search.assert_not_called()
        sent_messages = fake_client.chat.completions.create.call_args.kwargs[
            "messages"
        ]
        memory_messages = [
            message for message in sent_messages
            if "Historical conversation excerpts" in message["content"]
        ]
        self.assertEqual(len(memory_messages), 1)
        self.assertIn("Archived chair discussion.", memory_messages[0]["content"])


if __name__ == "__main__":
    unittest.main()
