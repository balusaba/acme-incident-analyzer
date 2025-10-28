FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install runtime deps
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy source and bundled sample data
COPY src ./src
COPY data ./data

# Optional: let us read outputs easily
VOLUME /app/out

# Default command (can be overridden by compose or docker run)
ENTRYPOINT ["python", "-m", "src.main"]
CMD ["analyze", "--inputs", "/app/data", "--outdir", "/out", "--provider", "mock"]

