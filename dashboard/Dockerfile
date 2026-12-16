FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3

RUN groupadd --gid 1000 app \
    && useradd --uid 1000 --gid 1000 --create-home --shell /usr/sbin/nologin app

WORKDIR /app
COPY dashboard.py /app/dashboard.py
COPY icon.png /app/icon.png

USER 1000:1000

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=3000 \
    LITECOIN_DATA=/data \
    LITECOIN_NETWORK=main \
    RPC_HOST=litecoind \
    RPC_PORT=9332

EXPOSE 3000

ENTRYPOINT ["python", "-u", "/app/dashboard.py"]
