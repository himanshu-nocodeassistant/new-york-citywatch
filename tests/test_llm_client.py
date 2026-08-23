"""LLM client seam: real OpenAI-compatible transport behind the injected llm boundary.

The LLM API is a system boundary (mocking policy, PRD section 15), so tests
inject a fake HTTP transport that returns pinned chat-completion payloads and
assert what the client actually sends: temperature 0, strict-JSON mode, the
composer/judge message shapes, and usage/cost accounting.
"""

from __future__ import annotations

import json
import os
import unittest
from unittest import mock

from blockbrief import llm
from blockbrief.llm import CodexSubscriptionLlm, LLMError, OpenAILlm, create_llm


def _completion(content: str, prompt_tokens: int = 100, completion_tokens: int = 50) -> dict:
    return {
        "choices": [{"message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "total_tokens": prompt_tokens + completion_tokens},
    }


class FakeTransport:
    """LLM HTTP boundary double: records requests, returns pinned completions."""

    def __init__(self, responses=None):
        self.responses = responses or []
        self.requests = []

    def chat_completion(self, model, messages, temperature, response_format=None):
        self.requests.append(
            {"model": model, "messages": messages, "temperature": temperature, "response_format": response_format}
        )
        return self.responses.pop(0) if self.responses else _completion('{"status": "supported", "reason": "ok"}')


class OpenAILlmTests(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()

    def test_compose_brief_parses_strict_json_and_sends_temperature_zero(self):
        content = json.dumps(
            {
                "summary": "Heat complaints recurred.",
                "snapshot_refs": [],
                "findings": [],
                "caveats": ["Thin data."],
            }
        )
        self.transport.responses = [_completion(content)]
        client = OpenAILlm(api_key="test-key", transport=self.transport)

        parsed = client.compose_brief({"place": {"zip_code": "11217"}})

        request = self.transport.requests[0]
        self.assertEqual(request["temperature"], 0)
        self.assertEqual(request["response_format"], {"type": "json_object"})
        self.assertEqual(parsed["summary"], "Heat complaints recurred.")
        self.assertEqual(parsed["caveats"], ["Thin data."])
        self.assertEqual(request["messages"][0]["role"], "system")
        self.assertIn("findings", request["messages"][0]["content"])

    def test_compose_brief_strips_markdown_code_fences(self):
        content = '```json\n{"summary": "s", "snapshot_refs": [], "findings": [], "caveats": []}\n```'
        self.transport.responses = [_completion(content)]
        client = OpenAILlm(api_key="test-key", transport=self.transport)

        parsed = client.compose_brief({})

        self.assertEqual(parsed["summary"], "s")

    def test_judge_entailment_returns_verdict(self):
        self.transport.responses = [_completion('{"status": "contradicted", "reason": "snippets disagree"}')]
        client = OpenAILlm(api_key="test-key", transport=self.transport)

        verdict = client.judge_entailment({"claim": "x", "confidence": "Moderate", "evidence_refs": []})

        self.assertEqual(verdict["status"], "contradicted")
        self.assertIn("supported", self.transport.requests[0]["messages"][0]["content"])

    def test_unparseable_content_raises_llm_error(self):
        self.transport.responses = [_completion("not json at all")]
        client = OpenAILlm(api_key="test-key", transport=self.transport)

        with self.assertRaises(LLMError):
            client.compose_brief({})

    def test_usage_and_cost_are_recorded(self):
        content = '{"summary": "s", "snapshot_refs": [], "findings": [], "caveats": []}'
        self.transport.responses = [_completion(content, prompt_tokens=1000, completion_tokens=500)]
        client = OpenAILlm(api_key="test-key", transport=self.transport)

        client.compose_brief({})
        summary = client.usage_summary()
        cost = client.cost_estimate()

        self.assertEqual(summary["composer_calls"], 1)
        self.assertEqual(summary["prompt_tokens"], 1000)
        self.assertEqual(summary["completion_tokens"], 500)
        self.assertGreater(cost, 0.0)

    def test_missing_api_key_raises(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            with self.assertRaises(RuntimeError):
                OpenAILlm(api_key="", transport=self.transport)

    def test_deepseek_key_sets_deepseek_defaults(self):
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-deepseek", "OPENAI_API_KEY": ""}):
            client = OpenAILlm()

        self.assertEqual(client.model, "deepseek-chat")
        self.assertEqual(client.transport.base_url, "https://api.deepseek.com")
        self.assertEqual(client.api_key, "sk-deepseek")

    def test_deepseek_key_wins_over_stale_openai_key(self):
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-deepseek", "OPENAI_API_KEY": "sk-stale"}):
            client = OpenAILlm(transport=self.transport)

        self.assertEqual(client.api_key, "sk-deepseek")

    def test_transport_failure_raises_llm_error(self):
        class BoomTransport:
            def chat_completion(self, *args, **kwargs):
                raise ConnectionError("network down")

        client = OpenAILlm(api_key="test-key", transport=BoomTransport())

        with self.assertRaises(LLMError):
            client.compose_brief({})

    def test_rate_limit_is_retried_with_backoff(self):
        class Flaky429:
            def __init__(self):
                self.calls = 0

            def chat_completion(self, *args, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    from blockbrief.llm import LLMHTTPError

                    raise LLMHTTPError(429, "rate limited", retry_after=2)
                return _completion('{"summary": "s", "snapshot_refs": [], "findings": [], "caveats": []}')

        transport = Flaky429()
        client = OpenAILlm(api_key="test-key", transport=transport, sleep=lambda seconds: None)

        parsed = client.compose_brief({})

        self.assertEqual(parsed["summary"], "s")
        self.assertEqual(transport.calls, 2)

    @mock.patch("blockbrief.llm.subprocess.run")
    def test_codex_subscription_transport_uses_local_cli_and_json_output(self, run):
        def fake_run(command, **kwargs):
            output_path = command[command.index("--output-last-message") + 1]
            with open(output_path, "w") as output:
                output.write('{"summary":"subscription"}')
            return mock.Mock(returncode=0, stdout="", stderr="")

        run.side_effect = fake_run
        client = CodexSubscriptionLlm()

        parsed = client.compose_brief({"place": {"zip_code": "11217"}})

        self.assertEqual(parsed["summary"], "subscription")
        command = run.call_args.args[0]
        self.assertEqual(command[:2], ["codex", "exec"])
        self.assertIn("--ephemeral", command)
        self.assertIn("--sandbox", command)
        self.assertIn("JSON-only subroutine", command[-1])

    def test_create_llm_defaults_to_subscription_provider(self):
        with mock.patch.dict(os.environ, {"LLM_PROVIDER": "codex"}):
            client = create_llm()
        self.assertIsInstance(client, CodexSubscriptionLlm)


class HttpPostTransportTests(unittest.TestCase):
    def test_request_url_and_headers_are_built_from_config(self):
        transport = llm.HttpPostTransport(api_key="secret", base_url="https://example.test/v1")
        transport._urlopen = lambda request: _FakeResponse(b'{"choices": []}')

        data = transport.chat_completion("m1", [{"role": "user", "content": "hi"}], 0, response_format={"type": "json_object"})

        self.assertEqual(data, {"choices": []})
        self.assertEqual(transport._last_url, "https://example.test/v1/chat/completions")
        self.assertEqual(transport._last_headers["Authorization"], "Bearer secret")
        self.assertEqual(transport._last_headers["Content-Type"], "application/json")


class _FakeResponse:
    def __init__(self, body: bytes):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.body
