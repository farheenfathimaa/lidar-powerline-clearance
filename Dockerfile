FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# System deps kept minimal; wheels are available for the selected Python stack.
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY config.yaml ./config.yaml
COPY data ./data

RUN pip install --upgrade pip && pip install .

# Run as non-root user
RUN useradd -m -u 1000 appuser && mkdir -p /app/output && chown -R appuser:appuser /app
USER appuser

ENTRYPOINT ["python", "-m", "lpc"]
CMD ["--help"]
