from __future__ import annotations

import http.client
import io
import json
import urllib.error

import pytest

from modeldiff.cases import TestCase
from modeldiff.config import load_config, parse_config
from modeldiff.errors import ProviderError, ValidationError
from modeldiff.providers import (
    OllamaProvider,
    OpenAICompatibleProvider,
    ReplayProvider,
    build_provider,
)

CASE = TestCase(
    id="c1", type="exact", input="Say hi", expected="hi", generation={"temperature": 0.5}
)


# --- config ------------------------------------------------------------------


def test_replay_config_resolves_outputs_relative_to_config(write_yaml, write_json):
    write_json("rec/out.json", {"outputs": {"c1": "hi"}})
    cfg = load_config(
        write_yaml("cfg/base.yaml", {"id": "b", "provider": "replay", "outputs": "../rec/out.json"})
    )
    provider = build_provider(cfg)
    assert provider.generate(CASE).output == "hi"


@pytest.mark.parametrize(
    ("data", "fragment"),
    [
        ({"id": "x", "provider": "replay"}, "'outputs' is a required property"),
        ({"id": "x", "provider": "ollama"}, "'model' is a required property"),
        (
            {"id": "x", "provider": "openai_compatible", "model": "m"},
            "'base_url' is a required property",
        ),
        (
            {"id": "x", "provider": "openai_compatible", "base_url": "http://localhost:8080/v1"},
            "'model' is a required property",
        ),
        (
            {
                "id": "x",
                "provider": "openai_compatible",
                "model": "m",
                "base_url": "localhost:8080/v1",
            },
            "base_url",
        ),
        (
            {
                "id": "x",
                "provider": "openai_compatible",
                "model": "m",
                "base_url": "http://localhost:8080/v1",
                "api_key_env": "",
            },
            "api_key_env",
        ),
        (
            {
                "id": "x",
                "provider": "openai_compatible",
                "model": "m",
                "base_url": "http://localhost:8080/v1",
                "api_key_env": "   ",
            },
            "api_key_env",
        ),
        ({"id": "x", "provider": "openai", "model": "m"}, "provider"),
        (
            {"id": "x", "provider": "replay", "outputs": "o.json", "modle": "m"},
            "'modle' was unexpected",
        ),
        (
            {"id": "x", "provider": "replay", "outputs": "o.json", "capture_output": "some"},
            "capture_output",
        ),
        ({"provider": "replay", "outputs": "o.json"}, "'id' is a required property"),
        (
            {"id": "x", "provider": "ollama", "model": "m", "base_url": "localhost:11434"},
            "base_url",
        ),
    ],
)
def test_invalid_configs(data, fragment):
    with pytest.raises(ValidationError) as exc:
        parse_config(data, "cfg.yaml")
    assert any(fragment in p for p in exc.value.problems), exc.value.problems


def test_config_must_be_mapping():
    with pytest.raises(ValidationError, match="top level must be a mapping"):
        parse_config(["id"], "cfg.yaml")


def test_secret_like_keys_are_redacted():
    cfg = parse_config(
        {
            "id": "x",
            "provider": "ollama",
            "model": "m",
            "metadata": {"api_key": "sk-123", "nested": {"Auth_Token": "t"}, "owner": "me"},
        }
    )
    public = cfg.public_dict()
    assert public["metadata"] == {
        "api_key": "<redacted>",
        "nested": {"Auth_Token": "<redacted>"},
        "owner": "me",
    }
    assert "sk-123" not in json.dumps(public)


# --- replay ------------------------------------------------------------------


def test_replay_missing_case_raises_provider_error(write_json):
    provider = ReplayProvider(write_json("o.json", {"outputs": {}}))
    with pytest.raises(ProviderError, match="no recorded output for case 'c1'"):
        provider.generate(CASE)


def test_replay_returns_recorded_latency_and_metadata(write_json):
    path = write_json(
        "o.json", {"outputs": {"c1": {"output": "hi", "latency_ms": 12.5, "metadata": {"k": 1}}}}
    )
    response = ReplayProvider(path).generate(CASE)
    assert (response.output, response.recorded_latency_ms, response.metadata) == (
        "hi",
        12.5,
        {"k": 1},
    )


@pytest.mark.parametrize(
    "data",
    [
        {"results": {}},
        {"outputs": {"c1": 5}},
        {"outputs": {"c1": {"text": "x"}}},
        {"outputs": {"c1": {"output": "x", "latency_ms": -1}}},
    ],
)
def test_replay_rejects_malformed_files(write_json, data):
    with pytest.raises(ValidationError):
        ReplayProvider(write_json("o.json", data))


# --- ollama (mocked; no server or model needed) ---------------------------------


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_ollama_sends_prompt_and_merged_options(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout):
        seen["url"] = request.full_url
        seen["body"] = json.loads(request.data)
        seen["timeout"] = timeout
        body = {
            "model": "m",
            "response": "hi",
            "eval_count": 3,
            "total_duration": 10,
            "context": [1, 2],
        }
        return FakeResponse(json.dumps(body).encode())

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    provider = OllamaProvider(
        "m", "http://localhost:11434/", options={"temperature": 0, "seed": 1}, timeout_s=9
    )
    response = provider.generate(CASE)

    assert response.output == "hi"
    assert response.metadata == {"model": "m", "eval_count": 3, "total_duration": 10}
    assert seen["url"] == "http://localhost:11434/api/generate"
    assert seen["timeout"] == 9
    assert seen["body"] == {
        "model": "m",
        "prompt": "Say hi",
        "stream": False,
        "options": {"temperature": 0.5, "seed": 1},  # case generation overrides config
    }


def test_ollama_connection_refused(monkeypatch):
    def fake_urlopen(request, timeout):
        raise urllib.error.URLError(ConnectionRefusedError("refused"))

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    with pytest.raises(ProviderError, match="could not reach Ollama .* is `ollama serve` running"):
        OllamaProvider("m").generate(CASE)


def test_ollama_http_error_includes_body(monkeypatch):
    def fake_urlopen(request, timeout):
        raise urllib.error.HTTPError(
            request.full_url, 404, "nf", {}, io.BytesIO(b'{"error":"model not found"}')
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    with pytest.raises(ProviderError, match="HTTP 404: .*model not found"):
        OllamaProvider("m").generate(CASE)


def test_ollama_timeout(monkeypatch):
    def fake_urlopen(request, timeout):
        raise TimeoutError("timed out")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    with pytest.raises(ProviderError, match="could not reach Ollama"):
        OllamaProvider("m").generate(CASE)


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        (b"<html>", "not JSON"),
        (b'{"error": "boom"}', "Ollama error: boom"),
        (b"{}", "no 'response' text"),
    ],
)
def test_ollama_bad_responses(monkeypatch, body, fragment):
    monkeypatch.setattr("urllib.request.urlopen", lambda request, timeout: FakeResponse(body))
    with pytest.raises(ProviderError, match=fragment):
        OllamaProvider("m").generate(CASE)


def test_ollama_describe_tolerates_missing_server(monkeypatch):
    def fake_urlopen(request, timeout):
        raise urllib.error.URLError("down")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    assert OllamaProvider("m").describe() == {
        "provider": "ollama",
        "model": "m",
        "base_url": "http://localhost:11434",
    }


# --- openai_compatible (mocked; no server or model needed) -------------------


def test_openai_compatible_build_provider_from_config():
    cfg = parse_config(
        {
            "id": "llamacpp-q4",
            "provider": "openai_compatible",
            "base_url": "http://localhost:8080/v1/",
            "model": "local-model",
            "options": {"temperature": 0, "seed": 42},
            "system": "Be concise.",
            "timeout_s": 30,
            "api_key_env": "LOCAL_LLM_API_KEY",
        }
    )
    provider = build_provider(cfg)
    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider.name == "openai_compatible"
    assert provider.model == "local-model"
    assert provider.base_url == "http://localhost:8080/v1"
    assert provider.options == {"temperature": 0, "seed": 42}
    assert provider.system == "Be concise."
    assert provider.timeout_s == 30
    assert provider.api_key_env == "LOCAL_LLM_API_KEY"
    assert "api_key_env" not in provider.describe()
    assert cfg.public_dict()["api_key_env"] == "<redacted>"


def test_openai_compatible_build_provider_minimal_defaults():
    cfg = parse_config(
        {
            "id": "minimal",
            "provider": "openai_compatible",
            "base_url": "http://localhost:8080/v1",
            "model": "local-model",
        }
    )
    provider = build_provider(cfg)
    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider.timeout_s == 120.0
    assert provider.options == {}
    assert provider.system is None
    assert provider.api_key_env is None


def test_openai_compatible_happy_path_no_system_no_auth(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout):
        seen["url"] = request.full_url
        seen["method"] = request.get_method()
        seen["content_type"] = request.get_header("Content-type")
        seen["authorization"] = request.get_header("Authorization")
        seen["body"] = json.loads(request.data)
        seen["timeout"] = timeout
        body = {
            "model": "local-model",
            "choices": [{"message": {"role": "assistant", "content": "hi"}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
        }
        return FakeResponse(json.dumps(body).encode())

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    provider = OpenAICompatibleProvider(
        model="local-model",
        base_url="http://localhost:8080/v1/",
        options={"temperature": 0, "seed": 42},
        timeout_s=15,
    )
    response = provider.generate(CASE)

    assert response.output == "hi"
    assert response.metadata == {
        "model": "local-model",
        "prompt_tokens": 5,
        "completion_tokens": 2,
        "total_tokens": 7,
    }
    assert seen["url"] == "http://localhost:8080/v1/chat/completions"
    assert seen["method"] == "POST"
    assert seen["content_type"] == "application/json"
    assert seen["authorization"] is None
    assert seen["timeout"] == 15
    assert seen["body"] == {
        "model": "local-model",
        "messages": [{"role": "user", "content": "Say hi"}],
        "stream": False,
        "temperature": 0.5,  # case generation overrides config
        "seed": 42,
    }


def test_openai_compatible_system_prompt_and_no_clobber(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout):
        seen["body"] = json.loads(request.data)
        body = {"choices": [{"message": {"content": "hello"}}]}
        return FakeResponse(json.dumps(body).encode())

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    case = TestCase(
        id="c2",
        type="exact",
        input="Ping",
        expected="hello",
        generation={"model": "evil-case-model", "messages": [{"role": "user", "content": "hack"}]},
    )
    provider = OpenAICompatibleProvider(
        model="safe-model",
        base_url="http://localhost:8000/v1",
        options={"model": "evil-opt-model", "messages": [], "stream": True, "top_p": 0.9},
        system="Answer in one word.",
    )
    response = provider.generate(case)

    assert response.output == "hello"
    assert response.metadata == {}
    assert seen["body"] == {
        "model": "safe-model",
        "messages": [
            {"role": "system", "content": "Answer in one word."},
            {"role": "user", "content": "Ping"},
        ],
        "stream": False,
        "top_p": 0.9,
    }


@pytest.mark.parametrize("usage_field", [{}, {"usage": None}])
def test_openai_compatible_missing_or_null_usage(monkeypatch, usage_field):
    body = {"choices": [{"message": {"content": "ok"}}], **usage_field}
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda request, timeout: FakeResponse(json.dumps(body).encode()),
    )
    response = OpenAICompatibleProvider("m", "http://localhost:1234/v1").generate(CASE)
    assert response.output == "ok"
    assert response.metadata == {}


def test_openai_compatible_usage_filters_invalid_token_counts(monkeypatch):
    body = {
        "choices": [{"message": {"content": "ok"}}],
        "usage": {"prompt_tokens": None, "completion_tokens": True, "total_tokens": 7},
    }
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda request, timeout: FakeResponse(json.dumps(body).encode()),
    )
    response = OpenAICompatibleProvider("m", "http://localhost:1234/v1").generate(CASE)
    assert response.output == "ok"
    assert response.metadata == {"total_tokens": 7}


def test_openai_compatible_api_key_sent_and_not_exposed(monkeypatch):
    secret = "sk-super-secret-value-123"
    seen = {}
    monkeypatch.setenv("MODELDIFF_TEST_API_KEY", secret)

    def fake_urlopen(request, timeout):
        seen["authorization"] = request.get_header("Authorization")
        body = {
            "model": "m",
            "choices": [{"message": {"content": "hi"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }
        return FakeResponse(json.dumps(body).encode())

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    provider = OpenAICompatibleProvider(
        model="m", base_url="http://localhost:8080/v1", api_key_env="MODELDIFF_TEST_API_KEY"
    )
    response = provider.generate(CASE)

    assert seen["authorization"] == f"Bearer {secret}"
    assert secret not in response.output
    assert secret not in json.dumps(response.metadata)
    assert secret not in json.dumps(provider.describe())
    assert secret not in repr(provider)


@pytest.mark.parametrize("value", [None, "", "   "])
def test_openai_compatible_missing_or_blank_api_key_env_raises(monkeypatch, value):
    var = "MODELDIFF_MISSING_KEY"
    if value is None:
        monkeypatch.delenv(var, raising=False)
    else:
        monkeypatch.setenv(var, value)
    provider = OpenAICompatibleProvider(
        model="m", base_url="http://localhost:8080/v1", api_key_env=var
    )
    with pytest.raises(ProviderError, match=var):
        provider.generate(CASE)


@pytest.mark.parametrize(
    ("raw_body", "expected"),
    [
        (b'{"error": {"message": "model not loaded"}}', "HTTP 404: model not loaded"),
        (b'{"error": "invalid request"}', "HTTP 404: invalid request"),
        (b"plain server failure", "HTTP 404: plain server failure"),
    ],
)
def test_openai_compatible_http_error(monkeypatch, raw_body, expected):
    def fake_urlopen(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 404, "nf", {}, io.BytesIO(raw_body))

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    with pytest.raises(ProviderError, match=expected):
        OpenAICompatibleProvider("m", "http://localhost:8080/v1").generate(CASE)


def test_openai_compatible_http_error_redacts_secret_and_truncates(monkeypatch):
    secret = "sk-echoed-secret-999"
    monkeypatch.setenv("MODELDIFF_ECHO_KEY", secret)
    long_msg = f"rejected token {secret} " + ("x" * 500)

    def fake_urlopen(request, timeout):
        body = json.dumps({"error": {"message": long_msg}}).encode()
        raise urllib.error.HTTPError(request.full_url, 401, "unauth", {}, io.BytesIO(body))

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    provider = OpenAICompatibleProvider(
        "m", "http://localhost:8080/v1", api_key_env="MODELDIFF_ECHO_KEY"
    )
    with pytest.raises(ProviderError) as exc:
        provider.generate(CASE)
    msg = str(exc.value)
    assert "HTTP 401:" in msg
    assert secret not in msg
    assert "<redacted>" in msg
    assert len(msg.split("HTTP 401: ", 1)[1]) <= 300


@pytest.mark.parametrize(
    "error",
    [
        urllib.error.URLError(ConnectionRefusedError("refused")),
        TimeoutError("timed out"),
        OSError("network unreachable"),
    ],
)
def test_openai_compatible_network_errors(monkeypatch, error):
    def fake_urlopen(request, timeout):
        raise error

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    with pytest.raises(ProviderError, match="could not reach OpenAI-compatible server"):
        OpenAICompatibleProvider("m", "http://localhost:8080/v1").generate(CASE)


def test_openai_compatible_incomplete_read(monkeypatch):
    class TruncatedResponse(FakeResponse):
        def read(self, *args, **kwargs):
            raise http.client.IncompleteRead(b'{"choices":')

    monkeypatch.setattr("urllib.request.urlopen", lambda request, timeout: TruncatedResponse())
    with pytest.raises(
        ProviderError,
        match=r"could not reach OpenAI-compatible server.*IncompleteRead",
    ):
        OpenAICompatibleProvider("m", "http://localhost:8080/v1").generate(CASE)


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        (b"<html>", "not JSON"),
        (b"\xff\xfe", "not JSON"),
        (b"[]", "must be a JSON object"),
        (b"{}", "no 'choices' list"),
        (b'{"choices": []}', "no 'choices' list"),
        (b'{"choices": "bad"}', "no 'choices' list"),
        (b'{"choices": [1]}', "choice must be an object"),
        (b'{"choices": [{}]}', "no 'message' object"),
        (b'{"choices": [{"message": "hi"}]}', "no 'message' object"),
        (b'{"choices": [{"message": {}}]}', "no string 'content'"),
        (b'{"choices": [{"message": {"content": 123}}]}', "no string 'content'"),
    ],
)
def test_openai_compatible_bad_responses(monkeypatch, body, fragment):
    monkeypatch.setattr("urllib.request.urlopen", lambda request, timeout: FakeResponse(body))
    with pytest.raises(ProviderError, match=fragment):
        OpenAICompatibleProvider("m", "http://localhost:8080/v1").generate(CASE)


def test_openai_compatible_describe():
    assert OpenAICompatibleProvider("m", "http://localhost:8080/v1/").describe() == {
        "provider": "openai_compatible",
        "model": "m",
        "base_url": "http://localhost:8080/v1",
    }
