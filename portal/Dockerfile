FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py .
COPY web ./web
# One worker with threads: the in-memory data is shared by every request.
CMD exec gunicorn --bind :$PORT --workers 1 --threads 8 --timeout 300 main:app
