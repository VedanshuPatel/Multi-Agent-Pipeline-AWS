"""The command line: ``python -m underwriting <input> <output>``.

Scores one case with the risk scoring agent. Input and output are each an ``s3://bucket/key``
URI or a local path. The result is written to the output and printed to stdout. Any failure
prints one ``error`` line to stderr and exits with 1.
"""

import argparse
import json
import os
import sys
import time
from collections.abc import Mapping, Sequence

import pydantic

from underwriting import prompts, storage
from underwriting.agents.risk_scoring import risk_scoring_agent
from underwriting.bootstrap import build_llm
from underwriting.config import Settings
from underwriting.llm import LLM, LLMResponse

CASE_SECTIONS = ("case_id", "intake", "enrichment")


def main(
    argv: Sequence[str] | None = None,
    *,
    llm: LLM | None = None,
    environ: Mapping[str, str] = os.environ,
) -> int:
    args = _parser().parse_args(argv)
    try:
        model = llm or build_llm(Settings.from_env(environ))
        result = score_case(storage.read_json(args.input), model)
        storage.write_json(args.output, result)
    except Exception as error:  # one clear line in the logs, then a non-zero exit code
        print(f"error {args.input}: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


def score_case(case: Mapping, llm: LLM) -> dict:
    """The risk assessment for one case, with what produced it: the model, why the fallback
    was needed (None if it wasn't), the prompt version, the tokens and the latency."""
    missing = [section for section in CASE_SECTIONS if section not in case]
    if missing:
        raise ValueError(f"case is missing: {', '.join(missing)}")
    recorder = _Recorder(llm)
    started = time.perf_counter()
    risk = risk_scoring_agent(case["intake"], case["enrichment"], recorder)
    latency_ms = round((time.perf_counter() - started) * 1000)
    response = recorder.response
    return {
        "case_id": case["case_id"],
        "risk": risk,
        "model": response.model,
        "fallback_error": response.fallback_error,
        "prompt_version": prompts.RISK_SCORING.version,
        "usage": {
            "input_tokens": response.usage.input_tokens,
            "output_tokens": response.usage.output_tokens,
        },
        "latency_ms": latency_ms,
    }


class _Recorder:
    """An ``LLM`` that passes every call through and keeps the last response, because the
    agent returns only its assessment."""

    def __init__(self, llm: LLM) -> None:
        self._llm = llm
        self.response: LLMResponse | None = None

    def __call__(
        self, *, instructions: str, prompt: str, schema: type[pydantic.BaseModel]
    ) -> LLMResponse:
        self.response = self._llm(instructions=instructions, prompt=prompt, schema=schema)
        return self.response


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m underwriting",
        description="Score one underwriting case with the risk scoring agent.",
    )
    parser.add_argument("input", help="the case: s3://bucket/key or a local path")
    parser.add_argument("output", help="where to write the result: s3://bucket/key or a path")
    return parser
