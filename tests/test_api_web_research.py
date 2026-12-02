import unittest
from collections import OrderedDict
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException

from backend import api


class APIWebResearchTests(unittest.TestCase):
    def test_latest_news_question_uses_web_sources_without_search_wording(self):
        client = Mock()
        history = OrderedDict()
        sources = [{
            "title": "Latest AI news",
            "url": "https://example.org/news",
            "text": "A recent public report.",
        }]
        with (
            patch.object(api, "_groq_client", client),
            patch.object(api, "_chat_history", history),
            patch.object(api, "search_web", return_value=sources) as search,
            patch.object(
                api,
                "answer_from_sources",
                return_value="A recent update. Sources: [1]",
            ) as answer,
        ):
            response = api.chat(
                api.ChatRequest(
                    message="What's the latest news about AI?",
                    session_id="latest-news-session",
                )
            )

        self.assertEqual(
            response.reply,
            "A recent update. Sources: [1]",
        )
        search.assert_called_once_with("What's the latest news about AI?")
        answer.assert_called_once()
        client.chat.completions.create.assert_not_called()

    def test_explicit_search_uses_public_sources_and_session_history(self):
        client = Mock()
        history = OrderedDict()
        sources = [{
            "title": "Public report",
            "url": "https://example.org/report",
            "text": "Report contents",
        }]
        with (
            patch.object(api, "_groq_client", client),
            patch.object(api, "_chat_history", history),
            patch.object(api, "build_task_fallback_context", return_value=""),
            patch.object(api, "search_web", return_value=sources) as search,
            patch.object(
                api,
                "answer_from_sources",
                return_value="The report says so. Sources: [1]",
            ) as answer,
        ):
            response = api.chat(
                api.ChatRequest(
                    message="Search the web for the public report",
                    session_id="research-session",
                )
            )

        self.assertIn("Sources:", response.reply)
        search.assert_called_once_with("Search the web for the public report")
        self.assertEqual(
            answer.call_args.kwargs["conversation"],
            [],
        )
        self.assertEqual(
            history["research-session"][-1],
            {"role": "assistant", "content": response.reply},
        )
        client.chat.completions.create.assert_not_called()

    def test_ordinary_question_does_not_trigger_web_search(self):
        client = Mock()
        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="A regular answer.")
                )
            ]
        )
        with (
            patch.object(api, "_groq_client", client),
            patch.object(api, "_chat_history", OrderedDict()),
            patch.object(api, "build_task_fallback_context", return_value=""),
            patch.object(api, "search_web") as search,
        ):
            response = api.chat(
                api.ChatRequest(message="What is a public document?")
            )

        self.assertEqual(response.reply, "A regular answer.")
        search.assert_not_called()
        client.chat.completions.create.assert_called_once()

    def test_failed_search_returns_an_explicit_api_error(self):
        history = OrderedDict()
        with (
            patch.object(api, "_groq_client", Mock()),
            patch.object(api, "_chat_history", history),
            patch.object(api, "build_task_fallback_context", return_value=""),
            patch.object(api, "search_web", side_effect=RuntimeError("offline")),
            self.assertRaises(HTTPException) as raised,
        ):
            api.chat(
                api.ChatRequest(
                    message="Search the web for a report",
                    session_id="offline-session",
                )
            )

        self.assertEqual(raised.exception.status_code, 502)
        self.assertEqual(history["offline-session"], [])


if __name__ == "__main__":
    unittest.main()
