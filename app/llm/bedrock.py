"""AWS Bedrock implementation of :class:`~app.llm.base.LLMClient`.

Uses the existing dormant settings (``aws_region`` / ``bedrock_model_id``). boto3
is imported lazily inside :meth:`complete` so importing this module — and running
the test suite — never requires boto3 or AWS credentials. Every provider error is
normalized to :class:`~app.llm.base.LLMError`.
"""

from __future__ import annotations

import json

from app.core.config import Settings
from app.core.logging import get_logger
from app.llm.base import LLMError

logger = get_logger(__name__)


class BedrockLLMClient:
    """Text completions via the Bedrock Runtime (Anthropic messages API)."""

    def __init__(self, settings: Settings) -> None:
        self._region = settings.aws_region or None
        self._model_id = settings.bedrock_model_id
        self._access_key = settings.aws_access_key_id or None
        self._secret_key = settings.aws_secret_access_key or None

    def complete(self, prompt: str, *, max_tokens: int, temperature: float) -> str:
        try:
            import boto3

            # Pass explicit creds when provided (a .env is loaded into Settings,
            # not os.environ); otherwise use boto3's default credential chain.
            kwargs: dict[str, str] = {}
            if self._region:
                kwargs["region_name"] = self._region
            if self._access_key and self._secret_key:
                kwargs["aws_access_key_id"] = self._access_key
                kwargs["aws_secret_access_key"] = self._secret_key
            client = boto3.client("bedrock-runtime", **kwargs)
            body = {
                "anthropic_version": "bedrock-2023-05-31",
                "max_tokens": max_tokens,
                "temperature": temperature,
                "messages": [{"role": "user", "content": prompt}],
            }
            response = client.invoke_model(
                modelId=self._model_id,
                body=json.dumps(body),
                contentType="application/json",
                accept="application/json",
            )
            payload = json.loads(response["body"].read())
            parts = payload.get("content") or []
            text = "".join(
                part.get("text", "") for part in parts if isinstance(part, dict)
            )
            if not text.strip():
                raise LLMError("empty completion from Bedrock")
            return text
        except LLMError:
            raise
        except Exception as exc:  # noqa: BLE001 - normalize all provider errors
            raise LLMError(str(exc)) from exc
