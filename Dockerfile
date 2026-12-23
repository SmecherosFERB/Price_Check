FROM python:3.12-slim
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONUNBUFFERED=1 DATA_DIR=/data TZ=Europe/Bucharest \
    FORWARDED_ALLOW_IPS="127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7"
WORKDIR /app
RUN pip install -q --no-cache-dir --root-user-action=ignore \
      "fastapi==0.115.*" "uvicorn==0.32.*" "httpx==0.27.*" "beautifulsoup4==4.*" "lxml>=5,<7" tzdata
COPY app/ /app/
RUN mkdir -p /data
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
RUN pip install --no-cache-dir "curl_cffi>=0.14.0"
