# Peining Zhang, peiniz1@uci.edu
"""Shared Gemini structured-output client with per-attempt usage accounting."""

from uuid import uuid4

from google import genai
from google.genai import errors, types
from pydantic import ValidationError

from ai_coder.shared.mcp_contracts import ToolError
from ai_coder.shared.schemas import ModelCall, OperationUsage
from ai_coder.shared.service_errors import ServiceError
from ai_coder.shared.usage import UsageLedger


class GeminiClient:
    """Make one observed request per operation with SDK retries disabled."""

    def __init__(self, settings, ledger: UsageLedger, client=None):
        """Allow fake SDK injection for tests without changing production behavior."""
        if not settings.gemini_model or settings.gemini_api_key.get_secret_value() in {"", "your_key_here"}:
            raise ValueError("Set GEMINI_API_KEY and GEMINI_MODEL before starting live mode")
        self.model = settings.gemini_model
        self._api_key = settings.gemini_api_key
        self.ledger = ledger
        self.client = client or genai.Client(
            api_key=settings.gemini_api_key.get_secret_value(),
            http_options=types.HttpOptions(
                timeout=int(settings.timeout_seconds * 1000),
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    async def generate(self, context, agent: str, prompt: str, schema):
        """Validate model output while recording actual provider usage on failure too."""
        call = ModelCall(
            call_id=uuid4(), agent=agent, model=self.model,
            status="failed", total_tokens=None,
        )
        try:
            response = await self.client.aio.models.generate_content(
                model=self.model, contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_json_schema=schema.model_json_schema(),
                ),
            )
            # Token totals come only from provider-reported metadata, including output
            # that later fails local schema validation. Never estimate missing usage.
            metadata = response.usage_metadata
            call.total_tokens = metadata.total_token_count if metadata else None
            call.status = "succeeded"
            return schema.model_validate_json(response.text or "")
        except Exception as exc:
            if isinstance(exc, errors.APIError):
                detail = (exc.message or "Provider rejected the request").replace(
                    self._api_key.get_secret_value(), "[redacted]",
                )[:400]
                message = f"Gemini API request failed (HTTP {exc.code}): {detail}"
            elif isinstance(exc, ValidationError):
                message = "Gemini response did not match the required output schema (ValidationError)"
            else:
                message = f"Gemini request failed ({type(exc).__name__})"
            raise ServiceError(ToolError(code="model_error", message=message)) from exc
        finally:
            self.ledger.record(context, OperationUsage(
                complete=call.total_tokens is not None, calls=[call],
            ))

    async def close(self):
        """Close SDK HTTP resources at application shutdown."""
        await self.client.aio.aclose()
