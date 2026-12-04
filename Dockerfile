# Image for the Cooperative Nursery Dashboard web app.
# The database lives on a volume at /var/lib/nursery; data/directory.json is copied in so a new volume starts with
# the current directory. See docker-compose.yml for the usual way to run it.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATABASE_PATH=/var/lib/nursery/app.sqlite
WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN useradd --system --uid 10001 nursery && mkdir -p /var/lib/nursery && chown nursery /var/lib/nursery
COPY nursery nursery
COPY data/directory.json data/directory.json

USER nursery
VOLUME /var/lib/nursery
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz')"
CMD ["sh", "-c", "python -m nursery init && python -m nursery serve --host 0.0.0.0 --port 8000"]
