import base64
import os
import re
import threading
import webbrowser
from email.header import decode_header, make_header
from email.message import EmailMessage
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
GOOGLE_SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/documents",
)
_EMAIL_ADDRESS = re.compile(
    r"[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9](?:[A-Z0-9.-]*[A-Z0-9])?\.[A-Z]{2,}",
    re.IGNORECASE,
)


def _configured_path(environment_name: str, default: Path) -> Path:
    value = os.environ.get(environment_name)
    path = Path(value).expanduser() if value else default
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path.resolve()


def _google_credentials() -> Any:
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as error:
        raise RuntimeError(
            "Google integration dependencies are missing. Install AIKO's "
            "requirements and try again."
        ) from error

    client_file = _configured_path(
        "AIKO_GOOGLE_OAUTH_CLIENT",
        PROJECT_ROOT / "Data" / "google-oauth-client.json",
    )
    token_file = _configured_path(
        "AIKO_GOOGLE_TOKEN_FILE",
        PROJECT_ROOT / "Data" / "google-token.json",
    )
    if not client_file.is_file():
        raise FileNotFoundError(
            "Google sign-in is not configured. Add a Google OAuth desktop "
            "client file at Data/google-oauth-client.json."
        )

    credentials = None
    if token_file.is_file():
        try:
            credentials = Credentials.from_authorized_user_file(
                str(token_file),
                GOOGLE_SCOPES,
            )
        except (OSError, ValueError) as error:
            raise RuntimeError(
                f"Could not read the saved Google sign-in: {error}"
            ) from error

    if (
        credentials is not None
        and credentials.valid
        and credentials.has_scopes(GOOGLE_SCOPES)
    ):
        return credentials
    if (
        credentials is not None
        and credentials.expired
        and credentials.refresh_token
        and credentials.has_scopes(GOOGLE_SCOPES)
    ):
        credentials.refresh(Request())
    else:
        flow = InstalledAppFlow.from_client_secrets_file(
            str(client_file),
            GOOGLE_SCOPES,
        )
        credentials = flow.run_local_server(port=0, open_browser=True)

    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(credentials.to_json(), encoding="utf-8")
    return credentials


def _google_service(service_name: str, version: str) -> Any:
    try:
        from googleapiclient.discovery import build
    except ImportError as error:
        raise RuntimeError(
            "Google integration dependencies are missing. Install AIKO's "
            "requirements and try again."
        ) from error
    return build(
        service_name,
        version,
        credentials=_google_credentials(),
        cache_discovery=False,
    )


def parse_google_request(query: str) -> tuple[str, str] | None:
    normalized = query.strip().strip(" \t\r\n.,!?")
    normalized = re.sub(
        r"^(?:(?:please|can you|could you|would you|will you)\s+|"
        r"i(?:\s+would|\s*['’]d)\s+like\s+you\s+to\s+|"
        r"i want you to\s+|"
        r"(?:i|we)\s+(?:want|need)\s+to\s+|"
        r"(?:i|we)(?:\s+would|\s*['’]d)\s+like\s+to\s+|"
        r"let(?:'|’)s\s+|lets\s+)",
        "",
        normalized,
        flags=re.IGNORECASE,
    )

    if re.fullmatch(
        r"(?:send|compose|write|draft)\s+(?:(?:me|us)\s+)?"
        r"(?:(?:an?|the|my)\s+)?(?:e-?mail)(?:\b.*)?",
        normalized,
        re.IGNORECASE,
    ):
        return "email_compose", ""

    if re.fullmatch(
        r"(?:check|read|show(?:\s+me)?|list|get|fetch|open)\s+(?:my\s+)?"
        r"(?:gmail|e-?mails?|inbox|mail)(?:\b.*)?|"
        r"do i have (?:any )?(?:new )?(?:e-?mails?|mail)",
        normalized,
        re.IGNORECASE,
    ):
        return "email_inbox", ""

    document_request = re.fullmatch(
        r"(?:draft|write|create|make|start)\s+(?:(?:me|us)\s+)?"
        r"(?:(?:a|an|the|new)\s+)?"
        r"(?:google\s+(?:docs?|documents?)|documents?|docs?)"
        r"(?:\s+in\s+google\s+docs?)?"
        r"(?:\s+(?:about|on|for|titled|called)\s+(.+?))?"
        r"(?:\s+in\s+google\s+docs?)?",
        normalized,
        re.IGNORECASE,
    )
    if document_request:
        return "document", (document_request.group(1) or "").strip()

    document_in_google_docs = re.fullmatch(
        r"(?:draft|write|create|make|start)\s+(?:(?:me|us)\s+)?"
        r"(?:(?:a|an|the|new)\s+)?"
        r"(.+?)\s+in\s+(?:(?:a|an|the)\s+)?google\s+"
        r"(?:docs?|documents?)",
        normalized,
        re.IGNORECASE,
    )
    if document_in_google_docs:
        return "document", document_in_google_docs.group(1).strip()
    return None


def document_title(topic: str) -> str:
    title = re.sub(r"^(?:about|on)\s+", "", topic.strip(), flags=re.IGNORECASE)
    title = re.sub(r"\s+", " ", title)
    return title[:120] or "AIKO Document"


def _decode_header(value: str) -> str:
    try:
        return str(make_header(decode_header(value)))
    except (LookupError, UnicodeError, ValueError):
        return value


def _decode_body_part(part: dict[str, Any]) -> str:
    if part.get("mimeType") == "text/plain":
        data = part.get("body", {}).get("data")
        if data:
            padded_data = data + "=" * (-len(data) % 4)
            return base64.urlsafe_b64decode(padded_data).decode(
                "utf-8",
                errors="replace",
            )
    for child in part.get("parts", []):
        text = _decode_body_part(child)
        if text:
            return text
    return ""


def read_recent_emails(limit: int = 5) -> list[dict[str, str]]:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10:
        raise ValueError("Choose between 1 and 10 recent emails to read.")
    service = _google_service("gmail", "v1")
    try:
        results = service.users().messages().list(
            userId="me",
            labelIds=["INBOX"],
            maxResults=limit,
        ).execute()
        messages = results.get("messages", [])
        emails = []
        for item in messages:
            message = service.users().messages().get(
                userId="me",
                id=item["id"],
                format="full",
            ).execute()
            payload = message.get("payload", {})
            headers = {
                header.get("name", "").casefold(): _decode_header(
                    header.get("value", "")
                )
                for header in payload.get("headers", [])
            }
            body = _decode_body_part(payload).strip()
            snippet = message.get("snippet", "")
            emails.append({
                "from": headers.get("from", "Unknown sender"),
                "subject": headers.get("subject", "(no subject)"),
                "date": headers.get("date", ""),
                "body": (body or snippet)[:800],
            })
        return emails
    except ImportError as error:
        raise RuntimeError("Google Gmail integration is unavailable.") from error


def send_email(recipient: str, subject: str, body: str) -> str:
    addresses = _EMAIL_ADDRESS.findall(recipient)
    if (
        len(addresses) != 1
        or addresses[0].casefold() != recipient.casefold()
        or "\r" in recipient
        or "\n" in recipient
    ):
        raise ValueError("Provide one valid recipient email address.")
    if not subject or "\r" in subject or "\n" in subject:
        raise ValueError("Provide a subject without line breaks.")
    if not body.strip():
        raise ValueError("The email body cannot be empty.")

    message = EmailMessage()
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
    service = _google_service("gmail", "v1")
    try:
        result = service.users().messages().send(
            userId="me",
            body={"raw": raw_message},
        ).execute()
    except ImportError as error:
        raise RuntimeError("Google Gmail integration is unavailable.") from error
    message_id = result.get("id")
    if not message_id:
        raise RuntimeError("Google did not confirm that the email was sent.")
    return str(message_id)


def create_google_document(title: str, body: str) -> tuple[str, str]:
    title = title.strip()
    body = body.strip()
    if not title:
        raise ValueError("A document title is required.")
    if not body:
        raise ValueError("The document draft is empty.")

    service = _google_service("docs", "v1")
    try:
        document = service.documents().create(
            body={"title": title[:200]},
        ).execute()
        document_id = document.get("documentId")
        if not document_id:
            raise RuntimeError("Google did not return a document ID.")
        service.documents().batchUpdate(
            documentId=document_id,
            body={
                "requests": [{
                    "insertText": {
                        "location": {"index": 1},
                        "text": body,
                    }
                }]
            },
        ).execute()
    except ImportError as error:
        raise RuntimeError("Google Docs integration is unavailable.") from error

    url = f"https://docs.google.com/document/d/{document_id}/edit"
    if not webbrowser.open(url):
        raise RuntimeError(
            f"Created the Google Doc, but could not open it automatically: {url}"
        )
    return document_id, url


class EmailDraftFlow:
    def __init__(self) -> None:
        self._draft: dict[str, str] | None = None
        self._lock = threading.RLock()

    def is_pending(self) -> bool:
        with self._lock:
            return self._draft is not None

    def begin(self) -> str:
        with self._lock:
            self._draft = {"step": "recipient"}
        return "Who should I send the email to? Please give me their email address."

    def handle_reply(self, reply: str) -> str:
        with self._lock:
            if self._draft is None:
                raise RuntimeError("There is no email draft awaiting a reply.")
            value = reply.strip()
            normalized = " ".join(
                re.sub(r"[.,!?]", "", value.casefold()).split()
            )
            if normalized in {
                "cancel",
                "cancel email",
                "cancel the email",
                "never mind",
                "nevermind",
                "don't send",
                "do not send",
            }:
                self._draft = None
                return "Canceled the email. Nothing was sent."

            step = self._draft["step"]
            if step == "recipient":
                addresses = _EMAIL_ADDRESS.findall(value)
                if len(addresses) != 1:
                    return "I need one valid email address for the recipient."
                self._draft["recipient"] = addresses[0]
                self._draft["step"] = "subject"
                return "What subject should I use?"
            if step == "subject":
                if not value:
                    return "What subject should I use?"
                if "\r" in value or "\n" in value:
                    return "Please provide the subject on one line."
                self._draft["subject"] = value
                self._draft["step"] = "body"
                return "What should the email say?"
            if step == "body":
                if not value:
                    return "What should the email say?"
                self._draft["body"] = value
                self._draft["step"] = "confirm"
                return (
                    "Please review the email before I send it:\n"
                    f"To: {self._draft['recipient']}\n"
                    f"Subject: {self._draft['subject']}\n\n"
                    f"{self._draft['body']}\n\n"
                    "Say “yes, send it” to send exactly this email, or "
                    "“cancel email” to cancel."
                )

            if normalized in {
                "yes",
                "yes send",
                "yes send it",
                "send",
                "send it",
                "confirm",
                "confirm send",
                "confirm sending",
                "go ahead and send",
                "go ahead and send it",
            }:
                recipient = self._draft["recipient"]
                send_email(
                    recipient,
                    self._draft["subject"],
                    self._draft["body"],
                )
                self._draft = None
                return f"Email sent to {recipient}."
            if normalized in {"no", "no send", "no don't send", "do not send"}:
                self._draft = None
                return "Canceled the email. Nothing was sent."
            return (
                "I have not sent it. Say “yes, send it” to send the email as "
                "read back, or “cancel email” to cancel."
            )

class DocumentDraftFlow:
    def __init__(self) -> None:
        self._awaiting_topic = False
        self._lock = threading.Lock()

    def is_pending(self) -> bool:
        with self._lock:
            return self._awaiting_topic

    def begin(self, topic: str) -> str | None:
        topic = topic.strip()
        with self._lock:
            if not topic:
                self._awaiting_topic = True
                return None
            self._awaiting_topic = False
        return topic

    def handle_reply(self, reply: str) -> str | None:
        value = reply.strip()
        if value.casefold().strip(" \t\r\n.,!?") in {
            "cancel",
            "cancel document",
            "never mind",
            "nevermind",
        }:
            with self._lock:
                self._awaiting_topic = False
            return None
        with self._lock:
            if not self._awaiting_topic:
                raise RuntimeError("There is no document draft awaiting a topic.")
            if not value:
                return ""
            self._awaiting_topic = False
        return value


email_draft_flow = EmailDraftFlow()
document_draft_flow = DocumentDraftFlow()
