FROM python:3.12-alpine
WORKDIR /app
COPY seedwatch ./seedwatch
ENV PORT=8995 ARR_CONFIG_DIR=/appdata PYTHONUNBUFFERED=1
EXPOSE 8995
HEALTHCHECK --interval=60s --timeout=5s CMD wget -qO- http://127.0.0.1:8995/api/health >/dev/null || exit 1
CMD ["python", "-m", "seedwatch"]
