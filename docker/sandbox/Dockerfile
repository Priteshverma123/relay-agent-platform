# Agent sandbox: where the coding and review agents read, edit and execute code.
# No credentials, non-root (uid 1000), read-only rootfs at runtime (the provider mounts a per-run
# workspace volume and tmpfs for /tmp and $HOME), network only via the egress proxy.
ARG PYTHON_IMAGE=public.ecr.aws/docker/library/python:3.12-slim-bookworm
FROM ${PYTHON_IMAGE}
RUN apt-get update && apt-get install -y --no-install-recommends git ripgrep ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
# Test runner + the deterministic analyzers used by the review agent (pinned).
RUN pip install --no-cache-dir --disable-pip-version-check pytest==8.3.4 ruff==0.8.4 bandit==1.8.0 pyyaml==6.0.2
RUN groupadd --gid 1000 agent && useradd --uid 1000 --gid 1000 --create-home --home-dir /home/agent agent \
    && mkdir -p /workspace && chown 1000:1000 /workspace \
    && git config --system init.defaultBranch main && git config --system --add safe.directory /workspace
ENV PYTHONDONTWRITEBYTECODE=1 PIP_NO_INPUT=1
USER 1000:1000
WORKDIR /workspace
CMD ["sleep", "infinity"]
