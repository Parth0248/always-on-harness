FROM python:3.13-slim

ARG INSTALL_CLAUDE=0
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
WORKDIR /app

COPY requirements-claude.txt .
RUN if [ "$INSTALL_CLAUDE" = "1" ]; then pip install --no-cache-dir -r requirements-claude.txt; fi \
    && mkdir -p /var/lib/relay && chown 10001:10001 /var/lib/relay
COPY harness ./harness

USER 10001:10001
EXPOSE 8765
CMD ["python", "-m", "harness", "--host", "0.0.0.0", "--data", "/var/lib/relay"]
