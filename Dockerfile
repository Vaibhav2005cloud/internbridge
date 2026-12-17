FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 INSTANCE_DIR=/data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --create-home appuser && mkdir /data && chown appuser /data
USER appuser
VOLUME /data
EXPOSE 8000
CMD ["sh", "-c", "set -e; flask --app wsgi db upgrade; exec gunicorn --bind \"0.0.0.0:${PORT:-8000}\" --workers \"${WEB_CONCURRENCY:-3}\" --access-logfile - --error-logfile - --capture-output wsgi:app 2>&1"]
