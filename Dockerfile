FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends poppler-utils \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE.md ./
COPY src ./src
RUN pip install --no-cache-dir . \
 && useradd --create-home --uid 10001 app
USER app

ENV PYTHONUNBUFFERED=1
EXPOSE 8000 8001
CMD ["gunicorn", "-w", "2", "--timeout", "120", "-b", "0.0.0.0:8000", "healthsync.web.app:create_app()"]
