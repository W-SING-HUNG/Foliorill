FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 FOLIORILL_DATA=/data TMPDIR=/spool
WORKDIR /srv/foliorill
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt && \
    groupadd --gid 10001 foliorill && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin foliorill && \
    mkdir /data /spool && chown foliorill:foliorill /data /spool && chmod 700 /data /spool
COPY --chown=foliorill:foliorill LICENSE THIRD_PARTY.md ./
COPY --chown=foliorill:foliorill app ./app
COPY --chown=foliorill:foliorill web ./web
COPY --chown=foliorill:foliorill locales ./locales
COPY --chown=foliorill:foliorill scripts/backup.py ./scripts/backup.py
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=4s --start-period=20s CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=3).read()"]
CMD ["python","-m","uvicorn","app.main:app","--host","0.0.0.0","--port","8000","--no-server-header","--no-access-log"]
