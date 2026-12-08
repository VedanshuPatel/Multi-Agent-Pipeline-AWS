"""Shared test setup. No test calls the network.

Fixtures:
- `fake_llm`: the FakeLLM class. `fake_llm(output, ...)` builds a stub LLM that answers each
  call with the given output matching the requested schema, and records every call.
- `exploding_llm`: an LLM that fails the test if it is ever called.
"""

import pytest

from underwriting.llm import LLMResponse, Usage

FAKE_USAGE = Usage(input_tokens=100, output_tokens=50)


class FakeLLM:
    """Stub and spy: returns the given output whose type is the requested schema."""

    def __init__(self, *outputs):
        self.calls = []
        self._outputs = {type(output): output for output in outputs}

    def __call__(self, *, instructions, prompt, schema):
        self.calls.append({"instructions": instructions, "prompt": prompt, "schema": schema})
        return LLMResponse(output=self._outputs[schema], usage=FAKE_USAGE, model="fake-model")


def _exploding_llm(**kwargs):
    raise AssertionError("the LLM must not be called in this situation")


@pytest.fixture
def fake_llm():
    return FakeLLM


@pytest.fixture
def exploding_llm():
    return _exploding_llm
