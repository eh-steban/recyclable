"""The adapter's own retry is the only retry around an Anthropic call."""

from src.infra.external.anthropic_client import AnthropicClient


def test_sdk_built_in_retries_are_disabled() -> None:
    client = AnthropicClient(api_key="test")

    assert client._client.max_retries == 0
