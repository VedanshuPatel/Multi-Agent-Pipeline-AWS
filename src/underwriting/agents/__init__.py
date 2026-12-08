"""The risk scoring agent, unchanged from the Week 8 pipeline.

It is a plain function: it receives exactly the data it needs plus an injected ``llm``, makes one
LLM call for its reasoning step, and returns a plain dict. The LLM interprets; code holds the
rules.
"""
