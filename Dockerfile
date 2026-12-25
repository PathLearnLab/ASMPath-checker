FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    CHECKER_INPUT_DIR=/workspace/input \
    CHECKER_OUTPUT_DIR=/workspace/output \
    CHECKER_TMP_DIR=/tmp \
    CHECKER_TEST_TIMEOUT=5

RUN apt-get update \
    && apt-get install -y --no-install-recommends nasm binutils gdb \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 checker \
    && useradd --uid 10001 --gid 10001 --shell /usr/sbin/nologin --create-home checker \
    && mkdir -p /app /workspace/input /workspace/output \
    && chown -R checker:checker /workspace

COPY checker /app/checker

USER 10001:10001
WORKDIR /tmp

ENTRYPOINT ["python3", "-m", "checker.main"]
