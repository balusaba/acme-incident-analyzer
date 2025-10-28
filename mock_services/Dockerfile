FROM python:3.11-slim

# Add curl for healthcheck and CA bundle for TLS
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY mock_services/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY mock_services/app.py app.py
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
