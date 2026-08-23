"""Real LLM client behind the injected ``llm`` boundary.

The composer contract (PRD section 10) is one call at temperature 0 with
strict JSON; the verifier contract is one entailment-judge call per finding
(capped at 8 by the pipeline). This client implements both over an
OpenAI-compatible chat-completions endpoint, records token usage and
wall-clock time for the eval harness cost/latency metrics, and only ever
sees the retrieval-only context the pipeline hands it.

Live runs use the locally signed-in Codex CLI and the ChatGPT plan by default.
Set ``LLM_PROVIDER=openai`` or ``LLM_PROVIDER=deepseek`` to use an
OpenAI-compatible API key instead. ``LLM_JSON_MODE`` remains available for
API providers that reject ``response_format``.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

from blockbrief.config import env_or

# Measured in the Day 6 live eval (2026-08-04): the mini-class default
# over-labels same-dataset findings as Strong and contradicts stats, failing
# the tier discipline; gpt-4o passes the eval gate with per-report cost under
# the PRD's $0.10 target. Pin gpt-4o until a cheaper model passes the gate.
DEFAULT_MODEL = "gpt-4o"
DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEEPSEEK_MODEL = "deepseek-chat"
DEEPSEEK_BASE_URL = "https://api.deepseek.com"

COMPOSER_SYSTEM_PROMPT = """\
You are a research analyst writing a "block diagnosis brief" for a New York City \
neighborhood (ZIP + community district). The context contains ONLY: the place key, \
snapshot metadata, deterministic statistics computed from public records, and top \
candidate evidence rows (dataset, row_id, url, snippet, date). \
Every number in your summary and findings must come from the stats or the cited \
evidence rows — never invent counts, row ids, dates, or sources.

Return strict JSON with exactly these keys:
- "summary": one paragraph (2-4 sentences), descriptive and correlational. Never \
causal: do not use "caused by", "driven by", or "due to".
- "snapshot_refs": array of evidence rows the summary references, each with \
dataset, row_id, url, snippet, date.
- "findings": array of at most 8 objects, each {claim, evidence_refs: [{dataset, \
row_id, url, snippet, date}], confidence, timeframe}. confidence is one of \
Strong / Moderate / Speculative. Strong requires evidence from at least two \
DIFFERENT datasets inside the SAME finding's evidence_refs (e.g. one 311 row and \
one HPD row). Two rows from the same dataset are one stream — such a finding is \
Moderate at most. Every finding must cite at least one evidence row that exists in \
the evidence list, and claims must be directly supported by the cited snippets and \
the provided stats (counts must match the stats windows). Speculative content is \
never allowed in findings — put it in caveats.

Confidence example: a heat claim citing two 311 rows is MODERATE (one stream); \
the same claim citing one 311 row and one HPD row is STRONG (two streams). A \
claim citing only DOB rows is never Strong. When in doubt, use Moderate.

Hard rules for findings:
- NEVER omit evidence_refs — a finding without at least one evidence_ref is invalid.
- Cite ONLY rows that exist in the evidence list, copying dataset, row_id, url, \
snippet, and date exactly. The "snippet" must be copied VERBATIM from the \
evidence row's "description" (which may be short, like "Other" or "N/A"); if \
the description is generic, you may copy the row's label instead.
- NEVER invent a row_id, url, or snippet. If no evidence row supports a claim, \
do not write the claim — the verifier rejects every citation that does not resolve.
- Every number in a claim must be EXACTLY the number in the stats table for that \
label and window (no rounding, no approximation). If you cannot verify the exact \
number, describe the pattern qualitatively (e.g. "the most common complaint type") \
without stating a number.
- The snapshot metadata includes "top_facts": the highest-count labels with their EXACT 12-month counts (and borough-baseline lift when available). Cover the top 2-3 facts with findings when the evidence pool contains rows for those labels, and quote the counts EXACTLY as given in top_facts — never round or restate them.
- Prefer writing findings from a top_facts "suggested_claim", copying the count verbatim (with commas); you may adjust only the label wording, and you must attach matching evidence rows. A wrong number is rejected by the verifier, so when in doubt, omit the number.
- The cited snippet must be about the same subject as the claim: a claim about \
violations must cite a violation row, a claim about heat must cite a heat row.
- If the snapshot total_records is very small (fewer than 20 records), write at \
most 2-3 findings and lead with caveats about thin data.
- "caveats": array of strings.

Order findings by the label_rank scores in the snapshot metadata when present \
(highest score first), and make sure the top-ranked labels are covered: when \
the evidence supports them, include at least one finding about the highest-\
ranked label(s). Timeframe is a short phrase such as "Jan-Jun 2026". Claims \
describe past and present only — no predictions."""

JUDGE_SYSTEM_PROMPT = """\
You are a strict entailment judge. Given a finding (claim, confidence, \
evidence_refs with snippet and date, and optionally the block's deterministic \
snapshot stats), decide whether the evidence as a whole supports the claim. \
Numbers are deterministic: when the claim cites counts or lifts, check them \
against the stats windows and baseline (e.g. "five complaints in six months" must \
match the stats; "higher than expected" must match the baseline lift). Qualitative \
claims must be entailed by the cited snippets. Verdicts:
- "supported": the snippets and/or stats state or directly imply the claim, and any \
numbers in the claim are consistent with the provided stats.
- "contradicted": the snippets contradict the claim.
- "absent": the snippets are about a different subject and do not address the claim.
- "near_miss": the snippets are related but do not fully support the claim (for \
example paraphrase mismatch, or the claim is stronger than the evidence).

Rules: a claim using causal language ("caused by", "driven by", "due to") is never \
supported. If the claim asserts a number that contradicts the stats, or a fact the \
snippets do not contain, it is "near_miss" or "absent". Return strict JSON: \
{"status": one of the verdicts, "reason": one sentence}}."""

VALID_JUDGE_STATUSES = {"supported", "contradicted", "absent", "near_miss"}

# Approximate list prices per 1M tokens (USD). Kept small and documented; the
# eval harness reports tokens and latency even when a model is absent from the
# table (cost then reports the default-mini price and is flagged as estimate).
MODEL_PRICES = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    # DeepSeek list prices (USD per 1M tokens); cache-hit pricing is cheaper.
    "deepseek-chat": (0.27, 1.10),
}
DEFAULT_PRICE = MODEL_PRICES["gpt-4o-mini"]


class LLMError(Exception):
    """The LLM boundary failed (transport, parsing, or invalid verdict)."""


class LLMHTTPError(LLMError):
    """A retryable (or not) HTTP error from the LLM endpoint, with Retry-After."""

    def __init__(self, status: int, message: str, retry_after: float | None = None):
        super().__init__(f"LLM HTTP {status}: {message[:200]}")
        self.status = status
        self.retry_after = retry_after


class HttpPostTransport:
    """HTTP boundary: one call shape (chat completions), injectable in tests."""

    def __init__(self, api_key: str | None = None, base_url: str = DEFAULT_BASE_URL, timeout: int = 90):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._last_url = ""
        self._last_headers = {}

    def chat_completion(self, model: str, messages: list[dict], temperature: float, response_format: dict | None = None) -> dict:
        payload = {"model": model, "messages": messages, "temperature": temperature}
        if response_format:
            payload["response_format"] = response_format
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        request = urllib.request.Request(f"{self.base_url}/chat/completions", data=body, headers=headers)
        self._last_url = request.full_url
        self._last_headers = dict(headers)
        try:
            with self._urlopen(request) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise LLMHTTPError(exc.code, detail, _retry_after_from_llm(exc, detail)) from exc

    def _urlopen(self, request):
        return urllib.request.urlopen(request, timeout=self.timeout)


class CodexSubscriptionTransport:
    """Run one JSON subroutine through the locally signed-in Codex client.

    This uses the ChatGPT-plan login held by Codex CLI. It does not send an API
    key to ``api.openai.com`` and does not use DeepSeek. The CLI's final
    message is the model response; progress and diagnostics stay on stderr.
    """

    def __init__(self, command: str = "codex", timeout: int = 180, cwd: str | None = None):
        self.command = command
        self.timeout = timeout
        self.cwd = cwd or tempfile.gettempdir()

    def chat_completion(
        self,
        model: str,
        messages: list[dict],
        temperature: float,
        response_format: dict | None = None,
    ) -> dict:
        if response_format and response_format.get("type") != "json_object":
            raise LLMError("Codex subscription transport supports JSON object responses only")
        prompt = self._prompt(messages)
        with tempfile.TemporaryDirectory(prefix="city-watch-codex-") as temp_dir:
            output_path = pathlib.Path(temp_dir) / "response.json"
            command = [
                self.command,
                "exec",
                "--ephemeral",
                "--skip-git-repo-check",
                "--sandbox",
                "read-only",
                "-C",
                self.cwd,
                "--output-last-message",
                str(output_path),
                "--",
                prompt,
            ]
            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise LLMError(f"Codex subscription request failed: {exc}") from exc
            if result.returncode != 0:
                detail = (result.stderr or result.stdout or "Codex exited with an error").strip()
                raise LLMError(f"Codex subscription request failed: {detail[-500:]}")
            try:
                content = output_path.read_text()
            except OSError as exc:
                raise LLMError("Codex subscription response file was not created") from exc
        return {
            "choices": [{"message": {"role": "assistant", "content": content}}],
            "usage": {},
        }

    @staticmethod
    def _prompt(messages: list[dict]) -> str:
        joined = "\n\n".join(
            f"<{message['role']}>\n{message['content']}\n</{message['role']}>"
            for message in messages
        )
        return (
            "Act as a JSON-only subroutine. Do not inspect files, run commands, or use tools. "
            "Follow the system instructions below. Return exactly one JSON object and no markdown.\n\n"
            + joined
        )


class OpenAILlm:
    """Production ``llm`` double with the composer/judge contract."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        transport=None,
        json_mode: bool = True,
        clock=time.monotonic,
        sleep=time.sleep,
    ):
        self.api_key = (
            api_key
            or os.environ.get("DEEPSEEK_API_KEY")
            or os.environ.get("OPENAI_API_KEY")
        )
        if not self.api_key:
            raise RuntimeError(
                "No LLM API key is set — add DEEPSEEK_API_KEY or OPENAI_API_KEY "
                "to .env (see .env.example) or pass api_key= to OpenAILlm."
            )
        # DeepSeek's key implies DeepSeek defaults unless the caller overrides.
        using_deepseek = api_key is None and os.environ.get("DEEPSEEK_API_KEY")
        self.model = model or env_or(
            "LLM_MODEL",
            DEEPSEEK_MODEL if using_deepseek else DEFAULT_MODEL,
        )
        default_base = DEEPSEEK_BASE_URL if using_deepseek else DEFAULT_BASE_URL
        self.transport = transport or HttpPostTransport(
            api_key=self.api_key,
            base_url=base_url or env_or("LLM_BASE_URL", default_base),
        )
        self.json_mode = json_mode and env_or("LLM_JSON_MODE", "on") != "off"
        self._clock = clock
        self._sleep = sleep
        self.usage = {
            "composer_calls": 0,
            "judge_calls": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "seconds": 0.0,
        }

    def compose_brief(self, context: dict) -> dict:
        """One composer call at temperature 0 with strict JSON; returns parsed output."""
        messages = [
            {"role": "system", "content": COMPOSER_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(context, indent=2, sort_keys=True)},
        ]
        return self._chat(messages, kind="composer")

    def judge_entailment(self, finding: dict) -> dict:
        """One judge call per finding; returns a verdict dict with a valid status."""
        messages = [
            {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(finding, indent=2, sort_keys=True)},
        ]
        result = self._chat(messages, kind="judge")
        status = (result or {}).get("status")
        if status not in VALID_JUDGE_STATUSES:
            raise LLMError(f"judge returned invalid status {status!r}")
        return result

    def _chat(self, messages: list[dict], kind: str) -> dict:
        started = self._clock()
        last_error = None
        for attempt in range(3):
            try:
                data = self.transport.chat_completion(
                    self.model,
                    messages,
                    temperature=0,
                    response_format={"type": "json_object"} if self.json_mode else None,
                )
                break
            except LLMHTTPError as exc:
                if exc.status != 429 or attempt == 2:
                    raise
                last_error = exc
            except LLMError:
                raise
            except Exception as exc:
                raise LLMError(f"{kind} request failed: {exc}") from exc
            self._sleep(min(max(last_error.retry_after or 2**attempt, 1), 60))
        else:
            raise last_error
        self.usage["seconds"] += self._clock() - started
        self.usage["composer_calls" if kind == "composer" else "judge_calls"] += 1
        usage = (data or {}).get("usage") or {}
        self.usage["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
        self.usage["completion_tokens"] += int(usage.get("completion_tokens") or 0)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"{kind} response missing choices[0].message.content") from exc
        return _parse_json(content, kind)

    def usage_summary(self) -> dict:
        """Token counts, call counts, and wall-clock seconds for eval metrics."""
        return dict(self.usage)

    def cost_estimate(self) -> float:
        """USD estimate from recorded tokens at the model's list price (0 if none)."""
        input_price, output_price = MODEL_PRICES.get(self.model, DEFAULT_PRICE)
        return (
            self.usage["prompt_tokens"] / 1_000_000 * input_price
            + self.usage["completion_tokens"] / 1_000_000 * output_price
        )


class CodexSubscriptionLlm(OpenAILlm):
    """LLM contract backed by a ChatGPT subscription through Codex CLI."""

    def __init__(self, model: str | None = None, timeout: int = 180):
        super().__init__(
            api_key="codex-subscription",
            model=model or env_or("CODEX_MODEL", "codex"),
            transport=CodexSubscriptionTransport(timeout=timeout),
        )


def create_llm():
    """Create the configured live client; subscription mode is the default."""
    provider = env_or("LLM_PROVIDER", "codex").lower()
    if provider in {"codex", "chatgpt", "subscription"}:
        return CodexSubscriptionLlm()
    if provider in {"openai", "api", "deepseek"}:
        return OpenAILlm()
    raise RuntimeError(f"Unknown LLM_PROVIDER {provider!r}; use codex, openai, or deepseek")


def _parse_json(content: str, kind: str) -> dict:
    text = content.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1] if "```" in text[3:] else text
        text = text.strip()
        if text.startswith("json"):
            text = text[4:].strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise LLMError(f"{kind} response was not JSON: {content[:200]!r}")
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise LLMError(f"{kind} response failed JSON parsing: {exc}") from exc
    if not isinstance(parsed, dict):
        raise LLMError(f"{kind} response JSON must be an object")
    return parsed


def _retry_after_from_llm(exc: urllib.error.HTTPError, detail: str) -> float | None:
    """Retry-After header, else the 'try again in Ns' hint OpenAI sends in the body."""
    header = exc.headers.get("Retry-After") if exc.headers else None
    if header:
        try:
            return float(header)
        except ValueError:
            pass
    import re

    match = re.search(r"in ([\d.]+)s", detail)
    return float(match.group(1)) if match else None
