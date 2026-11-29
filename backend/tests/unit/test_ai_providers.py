"""OllamaProvider against a mocked HTTP transport (no model is ever loaded), NullProvider,
AiService validation and the isotonic calibration artifact."""

from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest
from pydantic import BaseModel, ValidationError

from app.core.ai.calibration import AgreementFeatures, IsotonicArtifact, IsotonicCalibrator
from app.core.ai.providers import (
    AiInvalidOutputError,
    AiUnavailableError,
    NullProvider,
    OllamaProvider,
    build_provider,
)
from app.core.ai.service import AiService
from app.core.ai.tasks import AiTask, AiTaskRegistry
from app.core.i18n import l10n

SCHEMA = {"type": "object", "properties": {"label": {"type": "string"}}, "required": ["label"]}

TAGS = {
    "models": [
        {
            "name": "iKhalid/ALLaM:7b",
            "size": 4007997234,
            "details": {"family": "llama", "parameter_size": "7.0B", "quantization_level": "Q4_0"},
        },
        {"name": "bare:latest"},
    ]
}


def provider_with(handler: Callable[[httpx.Request], httpx.Response]) -> OllamaProvider:
    return OllamaProvider("http://ollama.test:11434/", transport=httpx.MockTransport(handler))


def chat_reply(content: str) -> httpx.Response:
    return httpx.Response(200, json={"message": {"role": "assistant", "content": content}})


def test_list_models_parses_tags() -> None:
    provider = provider_with(lambda request: httpx.Response(200, json=TAGS))
    models = provider.list_models()
    assert [m.name for m in models] == ["iKhalid/ALLaM:7b", "bare:latest"]
    assert models[0].size_bytes == 4007997234
    assert models[0].quantization == "Q4_0"
    assert models[1].family is None


def test_list_models_unreachable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(AiUnavailableError) as info:
        provider_with(refuse).list_models()
    assert info.value.code == "ai_unreachable"


def test_health() -> None:
    ok = provider_with(lambda request: httpx.Response(200, json={"version": "0.1"}))
    assert ok.health().connected
    down = provider_with(lambda request: httpx.Response(503))
    assert down.health() == down.health().__class__(connected=False, error="ai_unreachable")


def test_generate_json_sends_schema_and_parses_object() -> None:
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        seen.append(json.loads(request.content))
        return chat_reply('{"label": "personal"}')

    out = provider_with(handler).generate_json(
        "t.k", "classify", SCHEMA, "iKhalid/ALLaM:7b", 5.0, system="be brief"
    )
    assert out == {"label": "personal"}
    body = seen[0]
    assert body["format"] == SCHEMA
    assert body["stream"] is False
    assert body["model"] == "iKhalid/ALLaM:7b"
    assert body["messages"] == [
        {"role": "system", "content": "be brief"},
        {"role": "user", "content": "classify"},
    ]


def test_generate_json_retries_once_on_transport_error() -> None:
    calls = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return chat_reply('{"label": "x"}')

    assert provider_with(flaky).generate_json("t.k", "p", SCHEMA, "m", 1.0) == {"label": "x"}
    assert calls["n"] == 2


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("slow", request=r)), "ai_timeout"),
        (lambda r: (_ for _ in ()).throw(httpx.ConnectError("no", request=r)), "ai_unreachable"),
        (lambda r: httpx.Response(500), "ai_server_error"),
    ],
)
def test_generate_json_gives_up_after_one_retry(
    failure: Callable[[httpx.Request], httpx.Response], code: str
) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return failure(request)

    with pytest.raises(AiUnavailableError) as info:
        provider_with(handler).generate_json("t.k", "p", SCHEMA, "m", 1.0)
    assert info.value.code == code
    assert calls["n"] == 2


@pytest.mark.parametrize(
    ("status", "code"), [(404, "ai_model_not_found"), (400, "ai_request_rejected")]
)
def test_client_errors_are_not_retried(status: int, code: str) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(status, json={"error": "nope"})

    with pytest.raises(AiUnavailableError) as info:
        provider_with(handler).generate_json("t.k", "p", SCHEMA, "missing:1b", 1.0)
    assert info.value.code == code
    assert calls["n"] == 1


@pytest.mark.parametrize("content", ["not json", "[1, 2]", '"text"'])
def test_non_object_output_is_invalid(content: str) -> None:
    with pytest.raises(AiInvalidOutputError):
        provider_with(lambda r: chat_reply(content)).generate_json("t.k", "p", SCHEMA, "m", 1.0)


def test_malformed_envelope_is_invalid() -> None:
    with pytest.raises(AiInvalidOutputError):
        provider_with(lambda r: httpx.Response(200, json={"oops": 1})).generate_json(
            "t.k", "p", SCHEMA, "m", 1.0
        )


def test_null_provider() -> None:
    provider = NullProvider()
    assert provider.list_models() == []
    assert not provider.health().connected
    with pytest.raises(AiUnavailableError) as info:
        provider.generate_json("t.k", "p", SCHEMA, "m", 1.0)
    assert info.value.code == "ai_disabled"
    assert isinstance(build_provider("none", "http://x"), NullProvider)
    assert isinstance(build_provider("ollama", "http://x"), OllamaProvider)


class Label(BaseModel):
    label: str


TASK = AiTask(
    key="unit.classify", module="unit", name=l10n("C", "ت"), default_model="d:1b", output=Label
)


def test_ai_service_picks_model_and_validates() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        return chat_reply(json.dumps({"label": model}))

    service = AiService(provider_with(handler), models={}, timeout_s=5)
    assert service.run(TASK, "p").label == "d:1b"
    chosen = AiService(provider_with(handler), models={"unit.classify": "x:7b"}, timeout_s=5)
    assert chosen.run(TASK, "p").label == "x:7b"


def test_ai_service_rejects_output_that_breaks_the_contract() -> None:
    service = AiService(provider_with(lambda r: chat_reply('{"other": 1}')), models={}, timeout_s=5)
    with pytest.raises(AiInvalidOutputError):
        service.run(TASK, "p")


def test_task_registry() -> None:
    registry = AiTaskRegistry()
    assert registry.register(TASK) is TASK
    registry.register(TASK)  # identical re-registration is fine
    assert registry.get("unit.classify") is TASK
    assert TASK.json_schema["required"] == ["label"]
    other = AiTask(
        key="unit.classify", module="unit", name=l10n("X", "س"), default_model="d", output=Label
    )
    with pytest.raises(ValueError, match="already registered"):
        registry.register(other)
    with pytest.raises(ValueError, match="must look like"):
        AiTask(
            key="other.task", module="unit", name=l10n("X", "س"), default_model="d", output=Label
        )


def test_isotonic_artifact_validation() -> None:
    base = {"model": "m", "task": "t", "n_samples": 10}
    with pytest.raises(ValidationError):
        IsotonicArtifact.model_validate({**base, "x": [0.0, 1.0], "y": [0.9, 0.1]})
    with pytest.raises(ValidationError):
        IsotonicArtifact.model_validate({**base, "x": [1.0, 0.0], "y": [0.1, 0.9]})
    with pytest.raises(ValidationError):
        IsotonicArtifact.model_validate({**base, "x": [0.0, 1.0], "y": [0.1]})
    with pytest.raises(ValidationError):
        IsotonicArtifact.model_validate({**base, "x": [0.0, 1.0], "y": [0.1, 1.2]})


def test_isotonic_interpolation() -> None:
    artifact = IsotonicArtifact(
        model="m", task="t", x=[0.6, 0.8, 1.0], y=[0.2, 0.6, 0.9], n_samples=5
    )
    calibrator = IsotonicCalibrator(artifact)
    assert calibrator.name == "isotonic:m:t"
    assert calibrator.calibrated

    def at(max_support: float) -> float:
        # One agreeing signal: agreement is 1, so score = 0.5 + max_support / 2.
        features = AgreementFeatures(
            n_signals=1,
            support=1.0,
            opposition=0.0,
            max_support=max_support,
            hard_support=False,
            rules_agree=True,
            ai_agrees=False,
            strong_disagreement=False,
        )
        return calibrator.probability(features)

    assert at(0.0) == 0.2  # score 0.5: below the first threshold
    assert at(0.4) == pytest.approx(0.4)  # score 0.7: halfway between 0.6 and 0.8
    assert at(0.8) == pytest.approx(0.75)  # score 0.9: halfway between 0.8 and 1.0
    assert at(1.0) == 0.9
