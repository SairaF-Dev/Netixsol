"""Talking to WhatsApp (Meta Cloud API) and turning voice notes into text (Groq Whisper).

    send_text(phone_number_id, to, body)      reply to a customer
    download_media(media_id) -> (bytes, mime) a voice note or photo the customer sent
    transcribe(audio, mime) -> text           Urdu / English speech to text
    signature_ok(body, header)                was this webhook call really sent by Meta?

Tests and the evaluation never call Meta or Groq: they install fakes with set_clients().

WhatsApp rules that shape the code:
  * A normal (free-form) message may only be sent within 24 hours of the customer's last message.
    Replies are always inside that window; cart follow-ups check it (sales_tools.abandoned_carts).
  * Meta expects the webhook to answer quickly, so the agent works after the 200 response.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Protocol

import httpx

from app.config import get_settings

GRAPH = "https://graph.facebook.com"
GROQ_TRANSCRIBE = "https://api.groq.com/openai/v1/audio/transcriptions"


class WhatsAppError(RuntimeError):
    pass


class Messenger(Protocol):
    def send_text(self, phone_number_id: str, to: str, body: str) -> str: ...
    def download_media(self, media_id: str) -> tuple[bytes, str]: ...
    def send_image(self, phone_number_id: str, to: str, link: str, caption: str) -> str: ...


class Transcriber(Protocol):
    def transcribe(self, audio: bytes, mime: str) -> str: ...


class MetaMessenger:
    def __init__(self, token: str, version: str, timeout: float = 20):
        self._http = httpx.Client(timeout=timeout, headers={"Authorization": f"Bearer {token}"})
        self._v = version

    def send_text(self, phone_number_id: str, to: str, body: str) -> str:
        r = self._http.post(
            f"{GRAPH}/{self._v}/{phone_number_id}/messages",
            json={
                "messaging_product": "whatsapp",
                "to": to,
                "type": "text",
                "text": {"body": body[:4096], "preview_url": True},
            },
        )
        if r.status_code >= 400:
            raise WhatsAppError(f"send failed {r.status_code}: {r.text[:300]}")
        return r.json()["messages"][0]["id"]

    def send_image(self, phone_number_id: str, to: str, link: str, caption: str) -> str:
        """A photo by its public address (WhatsApp fetches it), e.g. a product photo on Unsplash."""
        r = self._http.post(
            f"{GRAPH}/{self._v}/{phone_number_id}/messages",
            json={
                "messaging_product": "whatsapp",
                "to": to,
                "type": "image",
                "image": {"link": link, "caption": caption[:1024]},
            },
        )
        if r.status_code >= 400:
            raise WhatsAppError(f"image send failed {r.status_code}: {r.text[:300]}")
        return r.json()["messages"][0]["id"]

    def download_media(self, media_id: str) -> tuple[bytes, str]:
        info = self._http.get(f"{GRAPH}/{self._v}/{media_id}")
        if info.status_code >= 400:
            raise WhatsAppError(f"media lookup failed {info.status_code}: {info.text[:300]}")
        meta = info.json()
        data = self._http.get(meta["url"])
        if data.status_code >= 400:
            raise WhatsAppError(f"media download failed {data.status_code}")
        return data.content, meta.get("mime_type", "application/octet-stream")


class GroqTranscriber:
    def __init__(self, api_key: str, model: str, timeout: float = 60):
        self._http = httpx.Client(timeout=timeout, headers={"Authorization": f"Bearer {api_key}"})
        self._model = model

    def transcribe(self, audio: bytes, mime: str) -> str:
        ext = {"audio/ogg": "ogg", "audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/wav": "wav"}.get(
            mime.split(";")[0].strip(), "ogg"
        )
        r = self._http.post(
            GROQ_TRANSCRIBE,
            files={"file": (f"voice.{ext}", audio, mime.split(";")[0])},
            # Urdu speech: without a language hint Whisper often writes Hindi (Devanagari) script.
            data={"model": self._model, "language": "ur", "temperature": "0", "response_format": "json"},
        )
        if r.status_code >= 400:
            raise WhatsAppError(f"transcription failed {r.status_code}: {r.text[:300]}")
        return (r.json().get("text") or "").strip()


_messenger: Messenger | None = None
_transcriber: Transcriber | None = None


def set_clients(messenger: Messenger | None = None, transcriber: Transcriber | None = None) -> None:
    global _messenger, _transcriber
    _messenger, _transcriber = messenger, transcriber


def messenger() -> Messenger:
    global _messenger
    if _messenger is None:
        s = get_settings()
        if not s.whatsapp_token:
            raise WhatsAppError("No WhatsApp token: set WHATSAPP_TOKEN in .env")
        _messenger = MetaMessenger(s.whatsapp_token, s.whatsapp_api_version)
    return _messenger


def transcriber() -> Transcriber:
    global _transcriber
    if _transcriber is None:
        s = get_settings()
        if not s.groq_api_key:
            raise WhatsAppError("No Groq key for voice notes: set GROQ_API_KEY in .env")
        _transcriber = GroqTranscriber(s.groq_api_key, s.voice_model)
    return _transcriber


def signature_ok(body: bytes, header: str | None, app_secret: str) -> bool:
    """Meta signs each webhook call with the app secret (X-Hub-Signature-256: sha256=<hex>)."""
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))
