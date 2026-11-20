import os
import requests
from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

import email_signature


class SendEmailTool(BaseTool):
    name = "send_email"
    description = (
        "Send an email using Brevo. "
        "Use this when the user asks you to send an email, draft a response to someone, or email a file/update. "
        "Freeda's own signature is appended automatically; do not add one yourself."
    )
    parameters = {
        "type": "object",
        "properties": {
            "to_email": {"type": "string", "description": "Recipient email address"},
            "to_name": {"type": "string", "description": "Recipient display name (optional)"},
            "subject": {"type": "string", "description": "Email subject line"},
            "body": {"type": "string", "description": "Email body content (plain text or HTML)"},
        },
        "required": ["to_email", "subject", "body"],
    }

    def __init__(self):
        super().__init__()
        self.api_key = os.environ.get("BREVO_API_KEY")
        self.sender_email = os.environ.get("BREVO_SENDER_EMAIL")
        self.sender_name = os.environ.get("BREVO_SENDER_NAME", "Freeda")

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        to_email = args.get("to_email")
        to_name = args.get("to_name", "")
        subject = args.get("subject")
        body = args.get("body")

        if not self.api_key or not self.sender_email:
            return ToolResult.text(
                "Error: BREVO_API_KEY or BREVO_SENDER_EMAIL is not set in the environment.",
                is_error=True,
            )

        if not to_email or not subject or not body:
            return ToolResult.text(
                "Error: to_email, subject, and body are all required.",
                is_error=True,
            )

        url = "https://api.brevo.com/v3/smtp/email"
        headers = {
            "accept": "application/json",
            "api-key": self.api_key,
            "content-type": "application/json",
        }
        payload = {
            "sender": {"name": self.sender_name, "email": self.sender_email},
            "to": [{"email": to_email, "name": to_name or to_email}],
            "subject": subject,
            "htmlContent": email_signature.html_body(body),
        }

        try:
            response = requests.post(url, headers=headers, json=payload, timeout=30)
            if response.status_code == 201:
                msg_id = response.json().get("messageId", "(no id)")
                return ToolResult.text(
                    f"Email sent successfully to {to_email}. Message ID: {msg_id}"
                )
            return ToolResult.text(
                f"Failed to send email. Brevo API returned {response.status_code}: {response.text[:300]}",
                is_error=True,
            )
        except Exception as e:
            return ToolResult.text(
                f"Error sending email: {str(e)}",
                is_error=True,
            )