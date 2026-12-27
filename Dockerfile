# One small image, used for both containers in compose.yaml: the app, and the sealed one that runs model-written code.
# Languages and the browser are downloaded when a run first needs them, and kept in a volume.
FROM ghcr.io/astral-sh/uv:0.9-python3.13-trixie-slim AS build
WORKDIR /src
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PROJECT_ENVIRONMENT=/opt/benchlab UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY README.md LICENSE ./
COPY LICENSES LICENSES
COPY benchlab benchlab
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.13-slim-trixie
# What the downloaded browser and Erlang expect to find on the system
RUN apt-get update && apt-get install -y --no-install-recommends \
        fonts-dejavu-core libasound2t64 libatk-bridge2.0-0t64 libatk1.0-0t64 libdbus-1-3 libexpat1 libgbm1 libglib2.0-0t64 \
        libncurses6 libnspr4 libnss3 libssl3t64 libstdc++6 libx11-6 libxcb1 libxcomposite1 libxdamage1 libxext6 libxfixes3 \
        libxkbcommon0 libxrandr2 \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 1000 --create-home benchlab \
    && install -d -o benchlab -g benchlab /data /tools \
    && install -d -o root -g benchlab -m 2770 /run/sandbox
COPY --from=build /opt/benchlab /opt/benchlab
ENV PATH=/opt/benchlab/bin:$PATH BENCHLAB_HOME=/data BENCHLAB_TOOLS=/tools PYTHONUNBUFFERED=1
USER benchlab
WORKDIR /data
EXPOSE 8765
CMD ["benchlab", "serve", "--host", "0.0.0.0"]
