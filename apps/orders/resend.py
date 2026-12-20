"""Django's way of sending email, through Resend (https://resend.com). Errors are OSError, as with a mail server."""
import httpx
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend


class Backend(BaseEmailBackend):
    transport = None            # the tests put their own here

    def send_messages(self, messages):
        sent = 0
        with httpx.Client(base_url="https://api.resend.com", timeout=settings.EMAIL_TIMEOUT, transport=self.transport,
                          headers={"Authorization": f"Bearer {settings.RESEND_API_KEY}"}) as http:
            for message in messages or []:
                if not message.to:
                    continue
                key = message.extra_headers.get("Idempotency-Key")       # sent again with the same one, it still arrives once
                body = {"from": message.from_email, "to": message.to, "subject": message.subject, "text": message.body}
                html = next((str(a[0]) for a in getattr(message, "alternatives", []) if a[1] == "text/html"), None)
                try:
                    answer = http.post("/emails", json=body | ({"html": html} if html else {}), headers={"Idempotency-Key": key} if key else {})
                except httpx.HTTPError as exc:
                    if self.fail_silently:
                        continue
                    raise OSError(f"Resend could not be reached ({type(exc).__name__}).") from exc
                if answer.is_success:
                    sent += 1
                elif not self.fail_silently:
                    raise OSError(f"Resend refused the email ({answer.status_code}).")
        return sent
