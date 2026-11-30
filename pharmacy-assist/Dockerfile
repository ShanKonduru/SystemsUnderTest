# PharmacyAssist: one image, two roles (the digital twin and the server). No LLM.
#   server (default):  python -m pharmacy_assist server --host 0.0.0.0     port 8600
#   twin:              python -m pharmacy_assist twin --host 0.0.0.0       port 8610
# Build context is the repository root, like the other apps (and CI's image publishing loop).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PHARMACY_DATA=/app/data \
    TWIN_DATA=/app/data

WORKDIR /app

COPY pharmacy-assist/requirements.txt .
RUN pip install -r requirements.txt

COPY pharmacy-assist/pharmacy_assist ./pharmacy_assist

# Non-root user; pharmacy.db or twin.json live in /app/data.
RUN useradd --create-home --uid 1000 app && mkdir -p /app/data && chown -R app:app /app
USER app
VOLUME ["/app/data"]

EXPOSE 8600 8610
CMD ["python", "-m", "pharmacy_assist", "server", "--host", "0.0.0.0"]
