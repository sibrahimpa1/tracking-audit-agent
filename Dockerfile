FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends chromium && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir "fastapi<0.130" "uvicorn<0.40"
COPY trackaudit ./trackaudit
COPY recordings ./recordings
COPY tracking_plan.json ./
ENV TRACKAUDIT_SERVICE=1 TRACKAUDIT_DB=/app/var/service.db CHROME=/usr/bin/chromium
RUN mkdir -p /app/var
EXPOSE 8000
CMD ["uvicorn", "trackaudit.api:app", "--host", "0.0.0.0", "--port", "8000"]
