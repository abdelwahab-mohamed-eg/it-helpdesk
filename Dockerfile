# Small image for a self-hosted helpdesk: Flask + SQLite, served by waitress.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    IT_HELPDESK_HOST=0.0.0.0 \
    IT_HELPDESK_PORT=8080 \
    IT_HELPDESK_DB=/data/helpdesk.db \
    IT_HELPDESK_BACKUP_DIR=/backups

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# The database and the backups live on host volumes - see docker-compose.yml.
RUN mkdir -p /data /backups
VOLUME ["/data", "/backups"]
EXPOSE 8080

COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

ENTRYPOINT ["docker-entrypoint.sh"]
