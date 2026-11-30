"""Перехід на запасну модель, коли основна перевантажена."""
from types import SimpleNamespace

import httpx
import pytest
from openai import APIStatusError

from spending_agent.agent import SpendingAgent
from spending_agent.config import LLMConfig
from spending_agent.demo_data import ensure_demo_db


def _error(status: int) -> APIStatusError:
    request = httpx.Request("POST", "https://example.test")
    return APIStatusError("boom", response=httpx.Response(status, request=request), body=None)


class FakeCompletions:
    def __init__(self, failures: dict[str, int]):
        self.failures = failures
        self.called: list[str] = []

    def create(self, model, **_kwargs):
        self.called.append(model)
        if model in self.failures:
            raise _error(self.failures[model])
        message = SimpleNamespace(content=f"відповідь від {model}", tool_calls=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _agent(tmp_path, failures):
    path = tmp_path / "demo.db"
    ensure_demo_db(path)
    config = LLMConfig("gemini", "https://example.test", "k", "main", ("spare1", "spare2"))
    agent = SpendingAgent(path, config=config)
    fake = FakeCompletions(failures)
    agent.client = SimpleNamespace(chat=SimpleNamespace(completions=fake))
    return agent, fake


def test_overloaded_main_model_falls_back(tmp_path):
    agent, fake = _agent(tmp_path, {"main": 503})
    answer = agent.ask("Скільки я витратив?")
    assert answer.model == "spare1"
    assert fake.called == ["main", "spare1"]


def test_bad_request_is_not_retried_on_other_models(tmp_path):
    agent, fake = _agent(tmp_path, {"main": 400})
    with pytest.raises(APIStatusError):
        agent.ask("Скільки я витратив?")
    assert fake.called == ["main"]


def test_error_surfaces_when_all_models_fail(tmp_path):
    agent, fake = _agent(tmp_path, {"main": 503, "spare1": 503, "spare2": 429})
    with pytest.raises(APIStatusError):
        agent.ask("Скільки я витратив?")
    assert fake.called == ["main", "spare1", "spare2"]
