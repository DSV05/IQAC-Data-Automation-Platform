FROM python:3.12-slim

RUN apt-get update && apt-get install -y \
    gcc libpq-dev curl poppler-utils tesseract-ocr-eng tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

COPY . .

# Ensure uploads directory exists with correct permissions
RUN mkdir -p /app/uploads && chmod 777 /app/uploads

RUN adduser --disabled-password --gecos '' appuser && \
    chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]
