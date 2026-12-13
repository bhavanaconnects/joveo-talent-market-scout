# Joveo Talent Market Scout - container image (Python 3.10, matches the project's minimum version)
FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    WEB_HOST=0.0.0.0 \
    PORT=8000 \
    LLM_FALLBACK_PROVIDER=none

WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install .

# Run as an unprivileged user; checkpoints and saved preferences are written to /app/data.
RUN useradd --create-home --uid 10001 scout && mkdir -p /app/data && chown scout /app/data
USER scout

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','8000'), timeout=4)"

# The server refuses to start on 0.0.0.0 unless ACCESS_TOKEN is set.
CMD ["python", "-m", "scout.web"]
