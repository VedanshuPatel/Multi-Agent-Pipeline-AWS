# The risk scoring agent as a one-shot job: read one case, score it, write the result, exit.
FROM python:3.15-slim

# Unbuffered output, so every line reaches the logs even if the container stops abruptly.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install . && useradd --create-home --uid 10001 agent

# Never run as root: the agent needs no privileges inside the container.
USER agent
ENTRYPOINT ["python", "-m", "underwriting"]
