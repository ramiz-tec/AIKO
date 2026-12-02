import base64
import unittest
from email import policy
from email.parser import BytesParser
from unittest.mock import patch

from backend import GoogleServices
import main


class GoogleRequestParsingTests(unittest.TestCase):
    def test_explicit_google_document_and_email_requests_are_routed(self):
        requests = {
            "send an email": ("email_compose", ""),
            "I want to send an email": ("email_compose", ""),
            "check my Gmail": ("email_inbox", ""),
            "show me my emails": ("email_inbox", ""),
            "draft a Google Doc about a volunteer plan": (
                "document",
                "a volunteer plan",
            ),
            "create a document about a project proposal in Google Docs": (
                "document",
                "a project proposal",
            ),
            "create a user agreement in a Google Doc": (
                "document",
                "user agreement",
            ),
            "write a privacy policy in Google Docs": (
                "document",
                "privacy policy",
            ),
            "what is Google Docs?": None,
            "write about local history": None,
            "create a user agreement": None,
        }
        for request, expected in requests.items():
            with self.subTest(request=request):
                self.assertEqual(
                    GoogleServices.parse_google_request(request),
                    expected,
                )


class EmailDraftFlowTests(unittest.TestCase):
    def test_sending_requires_explicit_confirmation_after_exact_readback(self):
        flow = GoogleServices.EmailDraftFlow()
        self.assertIn("email address", flow.begin().lower())
        self.assertIn(
            "subject",
            flow.handle_reply("Jane Doe <jane@example.com>").lower(),
        )
        self.assertIn("say", flow.handle_reply("Meeting update").lower())
        readback = flow.handle_reply(
            "The meeting has moved to 2 PM. Please let me know if that works."
        )
        self.assertIn("jane@example.com", readback)
        self.assertIn("Meeting update", readback)
        self.assertIn("moved to 2 PM", readback)
        self.assertTrue(flow.is_pending())

        with patch(
            "backend.GoogleServices.send_email",
            return_value="gmail-message-id",
        ) as send:
            response = flow.handle_reply("Yes, send it.")

        send.assert_called_once_with(
            "jane@example.com",
            "Meeting update",
            "The meeting has moved to 2 PM. Please let me know if that works.",
        )
        self.assertIn("Email sent to jane@example.com", response)
        self.assertFalse(flow.is_pending())

    def test_nonconfirmation_and_cancel_never_send(self):
        flow = GoogleServices.EmailDraftFlow()
        flow.begin()
        flow.handle_reply("jane@example.com")
        flow.handle_reply("Update")
        flow.handle_reply("Please see the attached notes.")

        with patch("backend.GoogleServices.send_email") as send:
            response = flow.handle_reply("maybe later")
            self.assertTrue(flow.is_pending())
            canceled = flow.handle_reply("cancel email")

        send.assert_not_called()
        self.assertIn("have not sent", response)
        self.assertIn("Nothing was sent", canceled)
        self.assertFalse(flow.is_pending())

    def test_invalid_recipient_does_not_advance_the_composition(self):
        flow = GoogleServices.EmailDraftFlow()
        flow.begin()

        response = flow.handle_reply("Jane Doe")

        self.assertIn("valid email address", response)
        self.assertTrue(flow.is_pending())

    def test_main_routes_replies_through_the_email_confirmation_flow(self):
        flow = GoogleServices.EmailDraftFlow()

        def run_turn(query):
            with (
                patch.object(main, "GetActiveChatLogPath", return_value="chat.json"),
                patch.object(main, "SetAssistantStatus"),
                patch.object(main, "extract_conversation_recall_query", return_value=None),
                patch.object(main, "should_search_web", return_value=False),
                patch.object(main, "append_to_chatlogs"),
                patch.object(main, "UpdateConversationOrbCategory", return_value="general"),
                patch.object(main, "ActivateConversation"),
                patch.object(main, "_speech_response", side_effect=lambda text: text),
                patch.object(main, "_speak_text"),
            ):
                main.MainExecution(query)

        with (
            patch.object(main.GoogleServices, "email_draft_flow", flow),
            patch("backend.GoogleServices.send_email", return_value="message-123") as send,
        ):
            run_turn("send an email")
            run_turn("jane@example.com")
            run_turn("Project update")
            run_turn("The timeline is on track.")
            send.assert_not_called()
            run_turn("yes, send it")

        send.assert_called_once_with(
            "jane@example.com",
            "Project update",
            "The timeline is on track.",
        )


class DocumentDraftFlowTests(unittest.TestCase):
    def test_document_request_can_collect_a_topic_before_creation(self):
        flow = GoogleServices.DocumentDraftFlow()

        self.assertIsNone(flow.begin(""))
        self.assertTrue(flow.is_pending())
        self.assertEqual(flow.handle_reply("volunteer plan"), "volunteer plan")
        self.assertFalse(flow.is_pending())

    def test_document_topic_prompt_can_be_canceled(self):
        flow = GoogleServices.DocumentDraftFlow()
        flow.begin("")

        self.assertIsNone(flow.handle_reply("cancel document"))
        self.assertFalse(flow.is_pending())

    def test_main_generates_and_opens_the_requested_google_document(self):
        url = "https://docs.google.com/document/d/doc-123/edit"
        with (
            patch.object(
                main,
                "GenerateDocumentDraft",
                return_value="A polished volunteer plan.",
            ) as generate,
            patch.object(
                main.GoogleServices,
                "create_google_document",
                return_value=("doc-123", url),
            ) as create,
        ):
            response = main._create_google_document("volunteer plan")

        generate.assert_called_once_with(
            "Create a polished document about the following request:\n"
            "volunteer plan"
        )
        create.assert_called_once_with(
            "volunteer plan",
            "A polished volunteer plan.",
        )
        self.assertIn(url, response)


class GoogleApiTests(unittest.TestCase):
    def test_send_email_uses_validated_headers_and_base64url_body(self):
        sent = {}

        class Request:
            def execute(self):
                return {"id": "message-123"}

        class Messages:
            def send(self, **kwargs):
                sent.update(kwargs)
                return Request()

        class Users:
            def messages(self):
                return Messages()

        class Gmail:
            def users(self):
                return Users()

        with patch(
            "backend.GoogleServices._google_service",
            return_value=Gmail(),
        ):
            result = GoogleServices.send_email(
                "jane@example.com",
                "Status update",
                "The draft is ready.",
            )

        raw = sent["body"]["raw"]
        decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
        message = BytesParser(policy=policy.default).parsebytes(decoded)
        self.assertEqual(result, "message-123")
        self.assertEqual(sent["userId"], "me")
        self.assertEqual(message["To"], "jane@example.com")
        self.assertEqual(message["Subject"], "Status update")
        self.assertEqual(message.get_content().strip(), "The draft is ready.")

    def test_read_recent_emails_reads_inbox_without_modifying_messages(self):
        body = base64.urlsafe_b64encode(b"Hello from the team.").decode("ascii")
        requests = []

        class Request:
            def __init__(self, value):
                self.value = value

            def execute(self):
                return self.value

        class Messages:
            def list(self, **kwargs):
                requests.append(("list", kwargs))
                return Request({"messages": [{"id": "message-1"}]})

            def get(self, **kwargs):
                requests.append(("get", kwargs))
                return Request({
                    "snippet": "Hello from the team.",
                    "payload": {
                        "mimeType": "text/plain",
                        "headers": [
                            {"name": "From", "value": "team@example.com"},
                            {"name": "Subject", "value": "Update"},
                            {"name": "Date", "value": "Tue, 2 Dec 2026"},
                        ],
                        "body": {"data": body},
                    },
                })

        class Users:
            def messages(self):
                return Messages()

        class Gmail:
            def users(self):
                return Users()

        with patch(
            "backend.GoogleServices._google_service",
            return_value=Gmail(),
        ):
            emails = GoogleServices.read_recent_emails()

        self.assertEqual(requests[0][0], "list")
        self.assertEqual(requests[0][1]["labelIds"], ["INBOX"])
        self.assertEqual(requests[1][0], "get")
        self.assertEqual(requests[1][1]["format"], "full")
        self.assertEqual(emails[0]["from"], "team@example.com")
        self.assertEqual(emails[0]["subject"], "Update")
        self.assertEqual(emails[0]["body"], "Hello from the team.")

    def test_google_document_is_populated_before_browser_open(self):
        calls = []

        class Request:
            def __init__(self, value):
                self.value = value

            def execute(self):
                return self.value

        class Documents:
            def create(self, **kwargs):
                calls.append(("create", kwargs))
                return Request({"documentId": "doc-123"})

            def batchUpdate(self, **kwargs):
                calls.append(("update", kwargs))
                return Request({})

        class Docs:
            def documents(self):
                return Documents()

        with (
            patch(
                "backend.GoogleServices._google_service",
                return_value=Docs(),
            ),
            patch("backend.GoogleServices.webbrowser.open", return_value=True) as open_url,
        ):
            document_id, url = GoogleServices.create_google_document(
                "Volunteer Plan",
                "Project goals and next steps.",
            )

        self.assertEqual(document_id, "doc-123")
        self.assertEqual(
            url,
            "https://docs.google.com/document/d/doc-123/edit",
        )
        self.assertEqual(calls[0][1]["body"]["title"], "Volunteer Plan")
        self.assertEqual(
            calls[1][1]["body"]["requests"][0]["insertText"]["text"],
            "Project goals and next steps.",
        )
        open_url.assert_called_once_with(url)
