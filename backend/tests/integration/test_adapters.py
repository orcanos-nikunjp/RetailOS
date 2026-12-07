"""Contract tests for the real external adapters, with the network replaced by httpx MockTransport."""

from __future__ import annotations

import json

import anthropic
import httpx
import httpx2
import pytest

from app.modules.ai.domain.provider import AIError, AIRequest
from app.modules.ai.infrastructure.anthropic_provider import AnthropicProvider
from app.modules.messaging.domain.gateway import GatewayError, Media, OutgoingMessage
from app.modules.messaging.infrastructure.whatsapp_cloud import WhatsAppCloudGateway
from app.shared.printing import NetworkPrinterDriver, PrinterError

# ---------- WhatsApp Cloud API ----------


def wa(handler) -> WhatsAppCloudGateway:
    return WhatsAppCloudGateway("token", "PHONE1", "WABA1", client=httpx.Client(transport=httpx.MockTransport(handler)))


@pytest.mark.req("WHA-01")
def test_whatsapp_sends_template_with_pdf():
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        assert req.headers["Authorization"] == "Bearer token"
        if req.url.path.endswith("/media"):
            return httpx.Response(200, json={"id": "MEDIA1"})
        body = json.loads(req.content)
        assert body["template"]["name"] == "invoice_pdf"
        header = body["template"]["components"][0]["parameters"][0]
        assert header["document"] == {"id": "MEDIA1", "filename": "INV-1.pdf"}
        return httpx.Response(200, json={"messages": [{"id": "wamid.ABC"}]})

    msg = OutgoingMessage(
        "919876543210",
        "invoice_pdf",
        "en",
        ["Priya", "INV/26-27/000001"],
        Media("INV-1.pdf", b"%PDF-1.4", "application/pdf"),
    )
    assert wa(handler).send(msg) == "wamid.ABC"
    assert [r.url.path for r in seen] == ["/v21.0/PHONE1/media", "/v21.0/PHONE1/messages"]


@pytest.mark.parametrize(("status", "retryable"), [(429, True), (500, True), (400, False)])
def test_whatsapp_errors_map_to_retryable(status, retryable):
    gw = wa(lambda req: httpx.Response(status, json={"error": {"message": "nope"}}))
    with pytest.raises(GatewayError) as e:
        gw.send(OutgoingMessage("91", "t", "en", []))
    assert e.value.retryable is retryable and "nope" in str(e.value)


def test_whatsapp_network_error_is_retryable():
    def handler(req):
        raise httpx.ConnectError("down")

    with pytest.raises(GatewayError) as e:
        wa(handler).send(OutgoingMessage("91", "t", "en", []))
    assert e.value.retryable


@pytest.mark.req("WHA-02")
def test_whatsapp_lists_templates():
    gw = wa(
        lambda req: httpx.Response(
            200, json={"data": [{"name": "invoice_pdf", "language": "en", "category": "UTILITY", "status": "APPROVED"}]}
        )
    )
    assert gw.list_templates()[0].status == "APPROVED"


# ---------- Anthropic (Claude): the SDK uses httpx2 ----------

REQ = AIRequest(
    feature="product_description", system="sys", text="Describe", schema={"type": "object"}, images=(b"\xff\xd8jpeg",)
)


def claude(handler) -> AnthropicProvider:
    client = anthropic.Anthropic(
        api_key="test-key", max_retries=0, http_client=httpx2.Client(transport=httpx2.MockTransport(handler))
    )
    return AnthropicProvider("test-key", client=client)


def message(text: str, stop_reason: str = "end_turn") -> dict:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 120, "output_tokens": 40},
    }


@pytest.mark.req("INV-06")
def test_claude_structured_output():
    def handler(req: httpx2.Request) -> httpx2.Response:
        body = json.loads(req.content)
        assert body["model"] == "claude-opus-5-5"
        assert body["output_config"]["format"]["type"] == "json_schema"
        assert body["messages"][0]["content"][0]["type"] == "image"
        return httpx2.Response(200, json=message('{"short_name": "Shirt"}'))

    result = claude(handler).complete_json(REQ, 20)
    assert result.data == {"short_name": "Shirt"} and result.tokens_in == 120


@pytest.mark.parametrize(
    ("status", "code"), [(401, "AI_NOT_CONFIGURED"), (429, "AI_RATE_LIMITED"), (500, "AI_UNAVAILABLE")]
)
def test_claude_errors(status, code):
    provider = claude(
        lambda req: httpx2.Response(status, json={"type": "error", "error": {"type": "x", "message": "m"}})
    )
    with pytest.raises(AIError) as e:
        provider.complete_json(REQ, 20)
    assert e.value.code == code


def test_claude_refusal_and_bad_json():
    with pytest.raises(AIError) as e:
        claude(lambda req: httpx2.Response(200, json=message("", "refusal"))).complete_json(REQ, 20)
    assert e.value.code == "AI_REFUSED"
    with pytest.raises(AIError) as e:
        claude(lambda req: httpx2.Response(200, json=message("not json"))).complete_json(REQ, 20)
    assert e.value.code == "AI_INVALID_OUTPUT"


def test_claude_offline():
    def handler(req):
        raise httpx2.ConnectError("no internet")

    with pytest.raises(AIError) as e:
        claude(handler).complete_json(REQ, 20)
    assert e.value.code == "AI_UNAVAILABLE"


# ---------- printer ----------


@pytest.mark.req("POS-08")
def test_network_printer_unreachable():
    with pytest.raises(PrinterError):
        NetworkPrinterDriver().send({"host": "127.0.0.1", "port": 9}, b"\x1b@")


def test_printer_needs_host():
    with pytest.raises(PrinterError):
        NetworkPrinterDriver().send({}, b"x")
