# Builds five images: `--target core`, `signer`, `trainer`, `demo` and `playground`.
# The website has its own file: web/Dockerfile.
FROM public.ecr.aws/docker/library/python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /bin/uv
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY signer/pyproject.toml signer/README.md signer/
COPY clients/python/pyproject.toml clients/python/README.md clients/python/
COPY demo/pyproject.toml demo/README.md demo/
COPY playground/pyproject.toml playground/README.md playground/
COPY research/pyproject.toml research/README.md research/

FROM build AS build-core
RUN uv sync --locked --no-dev --no-install-workspace
COPY src src
RUN uv sync --locked --no-dev --no-editable

FROM build AS build-signer
RUN uv sync --locked --no-dev --no-install-workspace --package tillkeeper-signer
COPY signer/src signer/src
RUN uv sync --locked --no-dev --no-editable --package tillkeeper-signer

FROM build AS build-demo
RUN uv sync --locked --no-dev --no-install-workspace --package tillkeeper-demo
COPY clients/python/src clients/python/src
COPY demo/src demo/src
RUN uv sync --locked --no-dev --no-editable --package tillkeeper-demo

FROM build AS build-playground
RUN uv sync --locked --no-dev --no-install-workspace --package tillkeeper-playground
COPY src src
COPY signer/src signer/src
COPY clients/python/src clients/python/src
COPY demo/src demo/src
COPY playground/src playground/src
RUN uv sync --locked --no-dev --no-editable --package tillkeeper-playground

FROM build AS build-trainer
RUN uv sync --locked --no-dev --no-install-workspace --package tillkeeper-research
COPY src src
COPY research/src research/src
RUN uv sync --locked --no-dev --no-editable --package tillkeeper-research

FROM public.ecr.aws/docker/library/python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS run
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
RUN useradd --uid 10001 --no-create-home tillkeeper && mkdir /data && chown tillkeeper /data
USER tillkeeper

FROM run AS signer
COPY --from=build-signer /app/.venv /app/.venv
EXPOSE 8401
CMD ["uvicorn", "--factory", "tillkeeper_signer.app:from_environment", "--host", "0.0.0.0", "--port", "8401", "--no-access-log"]

FROM run AS demo
COPY --from=build-demo /app/.venv /app/.venv

FROM run AS playground
COPY --from=build-playground /app/.venv /app/.venv
EXPOSE 8700
CMD ["uvicorn", "--factory", "tillkeeper_playground.app:from_environment", "--host", "0.0.0.0", "--port", "8700", "--no-access-log"]

FROM run AS trainer
USER root
# LightGBM uses this to work on several cores.
RUN apt-get update -qq && apt-get install -qq -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
USER tillkeeper
COPY --from=build-trainer /app/.venv /app/.venv
COPY results/payments.json /app/results/payments.json
COPY scripts/retrain.py /app/scripts/retrain.py
CMD ["python", "/app/scripts/retrain.py", "--every-days", "7", "--folder", "/data/training"]

FROM run AS core
COPY --from=build-core /app/.venv /app/.venv
EXPOSE 8400
CMD ["python", "-m", "tillkeeper.service", "api", "--host", "0.0.0.0"]
