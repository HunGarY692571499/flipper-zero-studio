# SONARIS – Flipper Zero Studio als Hugging Face Space (Docker, cpu-basic)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Hugging Face Spaces führen Container als Benutzer mit UID 1000 aus
RUN useradd -m -u 1000 user
WORKDIR /app
COPY requirements.txt pyproject.toml README.md LICENSE ./
COPY flipper_studio ./flipper_studio
COPY docs ./docs
ENV PYTHONPATH=/app
RUN pip install --upgrade pip && pip install -r requirements.txt && chown -R user:user /app

USER user
ENV HOME=/home/user \
    PORT=7860 \
    FLIPPER_STUDIO_HOSTED=1 \
    FLIPPER_STUDIO_MODE=sandbox \
    FLIPPER_STUDIO_SD=/tmp/flipper-zero-studio/sandbox_sd \
    FLIPPER_STUDIO_WORKSPACE=/tmp/flipper-zero-studio/workspace_apps \
    FLIPPER_STUDIO_CONFIG=/tmp/flipper-zero-studio/providers.json \
    XDG_CONFIG_HOME=/tmp/flipper-zero-studio/config

EXPOSE 7860
CMD ["sh", "-c", "python -m flipper_studio ui --host 0.0.0.0 --port ${PORT:-7860}"]
