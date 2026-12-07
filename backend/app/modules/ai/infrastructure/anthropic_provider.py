"""Claude adapter for the AIProvider port, using the official Anthropic SDK with structured JSON output."""

from __future__ import annotations

import base64
import json
from typing import cast

import anthropic
from anthropic.types.beta import BetaContentBlockParam, BetaMessageParam, BetaOutputConfigParam

from app.modules.ai.domain.provider import AIError, AIRequest, AIResult

DEFAULT_MODEL = "claude-opus-5-5"


class AnthropicProvider:
    def __init__(
        self, api_key: str, model: str = DEFAULT_MODEL, effort: str = "low", client: anthropic.Anthropic | None = None
    ) -> None:
        # Structured extraction and planning are routine tasks, so low effort keeps latency inside the 20 s budget.
        self.client = client or anthropic.Anthropic(api_key=api_key, max_retries=1)
        self.model = model
        self.effort = effort

    def complete_json(self, request: AIRequest, timeout_s: float) -> AIResult:
        content: list[BetaContentBlockParam] = [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/jpeg",
                    "data": base64.standard_b64encode(img).decode("ascii"),
                },
            }
            for img in request.images
        ]
        content.append({"type": "text", "text": request.text})
        messages: list[BetaMessageParam] = [{"role": "user", "content": content}]
        output_config = cast(
            BetaOutputConfigParam,
            {"effort": self.effort, "format": {"type": "json_schema", "schema": dict(request.schema)}},
        )
        try:
            response = self.client.with_options(timeout=timeout_s).beta.messages.create(
                model=self.model,
                max_tokens=4000,
                system=request.system,
                messages=messages,
                output_config=output_config,
                # Server-side fallback re-runs a declined request on a suitable model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APITimeoutError as exc:
            raise AIError("AI took too long; write it yourself", code="AI_TIMEOUT") from exc
        except anthropic.AuthenticationError as exc:
            raise AIError("AI key is not valid; check Settings > Integrations", code="AI_NOT_CONFIGURED") from exc
        except anthropic.RateLimitError as exc:
            raise AIError("AI is busy; try again in a minute", code="AI_RATE_LIMITED") from exc
        except anthropic.APIConnectionError as exc:
            raise AIError("No internet connection for AI", code="AI_UNAVAILABLE") from exc
        except anthropic.APIStatusError as exc:
            raise AIError(f"AI service error ({exc.status_code})", code="AI_UNAVAILABLE") from exc
        if response.stop_reason == "refusal":
            raise AIError("AI declined this request", code="AI_REFUSED")
        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise AIError("AI output did not match the schema", code="AI_INVALID_OUTPUT") from exc
        return AIResult(data, response.model, response.usage.input_tokens, response.usage.output_tokens)
