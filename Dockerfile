# Peining Zhang, peiniz1@uci.edu
FROM python:3.14-slim-bookworm AS app
COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /usr/local/bin/uv

WORKDIR /app
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --python /usr/local/bin/python --no-python-downloads

COPY src/ ./src/
COPY scripts/smoke_testing.py ./scripts/

FROM app AS testing
COPY --from=docker.io/library/docker:29.10.1-cli /usr/local/bin/docker /usr/local/bin/docker
# Clean venv with only the generated projects' pinned dependencies; the worker runs pytest here.
RUN uv venv /opt/target --python /usr/local/bin/python --no-python-downloads  && uv pip install --python /opt/target/bin/python -r src/ai_coder/shared/target-requirements.txt
ENV AI_CODER_TARGET_PYTHON=/opt/target/bin/python

FROM app AS runtime
