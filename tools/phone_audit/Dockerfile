FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app
WORKDIR /app

COPY requirements.txt requirements-dev.txt ./
RUN python -m pip install --no-cache-dir -r requirements-dev.txt && python -m pip check
COPY *.py DejaVuSansCondensed.ttf ./
COPY assets/ ./assets/
COPY tools/phone_audit/ ./tools/phone_audit/

ENTRYPOINT ["python", "-X", "utf8", "tools/phone_audit/phone_audit.py"]
