# The image agents' commands run in: no network, non-root, read-only root (set by `docker run`).
FROM python:3.12-slim

# git: read-only inspection by agents and the gates. safe.directory: the bind-mounted workspace is
# owned by the host user, and git refuses repositories owned by someone else.
RUN apt-get update \
 && apt-get install -y --no-install-recommends git coreutils \
 && rm -rf /var/lib/apt/lists/* \
 && git config --system --add safe.directory '*'

COPY sandbox-requirements.txt /tmp/sandbox-requirements.txt
RUN pip install --no-cache-dir -r /tmp/sandbox-requirements.txt && rm /tmp/sandbox-requirements.txt

RUN useradd -u 1000 -m forge
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER forge
WORKDIR /workspace
