"""WhatsApp Business Platform (Cloud API) adapter for the MessagingGateway port."""

from __future__ import annotations

from typing import Any

import httpx

from app.modules.messaging.domain.gateway import GatewayError, OutgoingMessage, TemplateInfo

GRAPH = "https://graph.facebook.com"


class WhatsAppCloudGateway:
    def __init__(
        self,
        access_token: str,
        phone_number_id: str,
        waba_id: str = "",
        api_version: str = "v21.0",
        client: httpx.Client | None = None,
    ) -> None:
        self.token, self.phone_id, self.waba_id, self.version = (
            access_token,
            phone_number_id,
            waba_id,
            api_version,
        )
        self.client = client or httpx.Client(timeout=15)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def _check(self, resp: httpx.Response) -> dict[str, Any]:
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("error", {}).get("message", resp.text)
            except ValueError:
                detail = resp.text
            retryable = resp.status_code == 429 or resp.status_code >= 500
            raise GatewayError(f"WhatsApp API {resp.status_code}: {detail}"[:500], retryable=retryable)
        data: dict[str, Any] = resp.json()
        return data

    def _upload(self, message: OutgoingMessage) -> str:
        assert message.media is not None
        try:
            resp = self.client.post(
                f"{GRAPH}/{self.version}/{self.phone_id}/media",
                headers=self._headers(),
                data={"messaging_product": "whatsapp", "type": message.media.mime_type},
                files={"file": (message.media.file_name, message.media.content, message.media.mime_type)},
            )
        except httpx.HTTPError as exc:
            raise GatewayError(f"WhatsApp not reachable: {exc}") from exc
        return str(self._check(resp)["id"])

    def send(self, message: OutgoingMessage) -> str:
        components: list[dict[str, Any]] = []
        if message.media is not None:
            media_id = self._upload(message)
            kind = "document" if message.media.mime_type == "application/pdf" else "image"
            media: dict[str, Any] = {"id": media_id}
            if kind == "document":
                media["filename"] = message.media.file_name
            components.append({"type": "header", "parameters": [{"type": kind, kind: media}]})
        if message.params:
            components.append({"type": "body", "parameters": [{"type": "text", "text": p} for p in message.params]})
        body = {
            "messaging_product": "whatsapp",
            "to": message.to,
            "type": "template",
            "template": {
                "name": message.template,
                "language": {"code": message.language},
                "components": components,
            },
        }
        try:
            resp = self.client.post(
                f"{GRAPH}/{self.version}/{self.phone_id}/messages", headers=self._headers(), json=body
            )
        except httpx.HTTPError as exc:
            raise GatewayError(f"WhatsApp not reachable: {exc}") from exc
        return str(self._check(resp)["messages"][0]["id"])

    def list_templates(self) -> list[TemplateInfo]:
        try:
            resp = self.client.get(
                f"{GRAPH}/{self.version}/{self.waba_id}/message_templates",
                headers=self._headers(),
                params={"fields": "name,language,category,status"},
            )
        except httpx.HTTPError as exc:
            raise GatewayError(f"WhatsApp not reachable: {exc}") from exc
        return [
            TemplateInfo(t["name"], t.get("language", ""), t.get("category", ""), t.get("status", ""))
            for t in self._check(resp).get("data", [])
        ]
