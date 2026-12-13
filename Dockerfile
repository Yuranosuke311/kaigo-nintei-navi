FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY static ./static
COPY samples ./samples
ENV DEMO_MODE=mock PORT=8080
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}
