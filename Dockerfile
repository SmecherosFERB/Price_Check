FROM python:3.12-slim
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONUNBUFFERED=1 DATA_DIR=/data
WORKDIR /app
RUN pip install -q --no-cache-dir --root-user-action=ignore \
      "fastapi==0.115.*" "uvicorn==0.32.*" "httpx==0.27.*" beautifulsoup4 lxml
COPY app/ /app/
RUN mkdir -p /data
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
