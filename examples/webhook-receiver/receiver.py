"""Receives Tahaqquq webhooks. Python 3.10 or newer, no packages.

    TAHAQQUQ_WEBHOOK_SECRET=whsec_... python receiver.py

It listens on http://127.0.0.1:28200. In production, put it behind HTTPS and keep the handled ids in your database.
"""

import hashlib
import hmac
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

MAX_AGE_SECONDS = 5 * 60
MAX_BODY_BYTES = 64 * 1024

SECRET = os.environ.get("TAHAQQUQ_WEBHOOK_SECRET", "")
HOST = os.environ.get("RECEIVER_HOST", "127.0.0.1")
PORT = 28200

# shortcut: forgotten when the program stops; use a table with a unique event id in a real system.
handled_ids: set[str] = set()


def is_genuine(secret: str, timestamp: str, signature: str, body: bytes, now: float) -> bool:
    """The signature proves who sent it. The time stops someone from sending an old message again."""
    if not (timestamp.isascii() and timestamp.isdigit()) or abs(now - int(timestamp)) > MAX_AGE_SECONDS:
        return False
    expected = "v1=" + hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode())


class Receiver(BaseHTTPRequestHandler):
    timeout = 10

    def do_POST(self) -> None:
        length = self.headers.get("Content-Length", "")
        if not (length.isascii() and length.isdigit()) or int(length) > MAX_BODY_BYTES:
            self.answer(413)
            return
        # Check the raw bytes. Parsing and writing the JSON again can change them.
        body = self.rfile.read(int(length))
        timestamp = self.headers.get("Tahaqquq-Timestamp", "")
        signature = self.headers.get("Tahaqquq-Signature", "")
        if not is_genuine(SECRET, timestamp, signature, body, time.time()):
            self.answer(401)
            return

        event = json.loads(body)
        # The id inside the body is signed. The Tahaqquq-Event-Id header is the same id, for logs.
        if event["id"] in handled_ids:
            print("already handled", event["id"])
        else:
            self.handle_event(event)
            handled_ids.add(event["id"])
        self.answer(204)

    def handle_event(self, event: dict) -> None:
        """Your own work goes here. If it fails, answer with an error and Tahaqquq sends the event again."""
        if event["type"] == "payment.updated":
            payment = event["data"]
            print(
                payment["reference"], payment["status"], payment["paid"], "of", payment["amount_due"], "JOD"
            )
        else:
            print("received", event["type"])

    def answer(self, status: int) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()


if __name__ == "__main__":
    if not SECRET:
        sys.exit("Set TAHAQQUQ_WEBHOOK_SECRET to the secret shown when you added the address.")
    print(f"Listening on http://{HOST}:{PORT}")
    HTTPServer((HOST, PORT), Receiver).serve_forever()
