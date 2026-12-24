FROM python:3.12-slim-bookworm
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends chromium && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY trackaudit ./trackaudit
COPY recordings ./recordings
COPY tracking_plan.json ./
# Chromium's own sandbox needs user namespaces, which containers usually don't get; the container
# (non-root, no extra capabilities) is the boundary instead.
ENV TRACKAUDIT_SERVICE=1 TRACKAUDIT_DB=/app/var/service.db CHROME=/usr/bin/chromium CHROME_NO_SANDBOX=1 PYTHONUNBUFFERED=1
RUN useradd --uid 10001 --create-home tally && mkdir -p /app/var && chown tally /app/var
USER tally
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=4)"]
CMD ["uvicorn", "trackaudit.api:app", "--host", "0.0.0.0", "--port", "8000"]
