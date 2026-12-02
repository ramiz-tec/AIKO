import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend.TaskPlanner import build_task_fallback_context
from backend import api


class TaskPlannerContextTests(unittest.TestCase):
    def test_detects_natural_action_requests(self):
        requests = (
            "I need you to install a code editor",
            "Could you please fix the broken layout?",
            "Help me write a note to my landlord",
        )

        for request in requests:
            with self.subTest(request=request):
                self.assertIsNotNone(build_task_fallback_context(request))

    def test_does_not_add_task_guidance_to_ordinary_questions(self):
        questions = (
            "How do I install a code editor?",
            "What is a good way to organize my desk?",
            "I need advice on choosing a laptop",
            "Can you make sense of this?",
        )

        for question in questions:
            with self.subTest(question=question):
                self.assertIsNone(build_task_fallback_context(question))

    def test_payment_requests_are_never_performed(self):
        context = build_task_fallback_context("Buy the cheapest available laptop")

        self.assertIsNotNone(context)
        self.assertIn("Never initiate or claim to complete a transaction", context)
        self.assertIn("research or compare options", context)

    def test_external_communication_is_draft_only(self):
        context = build_task_fallback_context("Send my landlord a repair request")

        self.assertIsNotNone(context)
        self.assertIn("drafting the message", context)
        self.assertIn("do not send, post, call, or book anything", context)

    def test_phone_context_lists_only_phone_capabilities(self):
        context = build_task_fallback_context(
            "Create a birthday card",
            platform="phone",
        )

        self.assertIsNotNone(context)
        self.assertIn("Generate images", context)
        self.assertNotIn("workspace projects", context)


class PhoneTaskFallbackIntegrationTests(unittest.TestCase):
    def test_chat_adds_phone_fallback_guidance_for_unhandled_actions(self):
        fake_client = Mock()
        fake_client.chat.completions.create.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="I can draft that for you.")
                )
            ]
        )
        session_id = "task-planner-test"

        with patch.object(api, "_groq_client", fake_client):
            try:
                response = api.chat(
                    api.ChatRequest(
                        message="Send my landlord a repair request",
                        session_id=session_id,
                    )
                )
            finally:
                api._chat_history.pop(session_id, None)

        self.assertEqual(response.reply, "I can draft that for you.")
        sent_messages = fake_client.chat.completions.create.call_args.kwargs[
            "messages"
        ]
        fallback_messages = [
            item
            for item in sent_messages
            if "may contact another person" in item["content"]
        ]
        self.assertEqual(len(fallback_messages), 1)
        self.assertIn("Answer questions and help draft text", fallback_messages[0]["content"])


if __name__ == "__main__":
    unittest.main()
