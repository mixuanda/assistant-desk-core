FROM node:24-bookworm-slim AS ui
WORKDIR /ui
COPY dashboard/package*.json ./
RUN --mount=type=secret,id=proxy_ca if [ -f /run/secrets/proxy_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/proxy_ca; fi; npm ci --ignore-scripts --no-fund --no-audit
COPY dashboard/ ./
RUN npm run build

FROM python:3.12-slim-bookworm AS build
WORKDIR /app
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN --mount=type=secret,id=proxy_ca if [ -f /run/secrets/proxy_ca ]; then export SSL_CERT_FILE=/run/secrets/proxy_ca PIP_CERT=/run/secrets/proxy_ca; fi; python -m pip install --no-cache-dir uv==0.13.9 && uv sync --frozen --no-dev --no-install-project
COPY adc/ ./adc/
COPY --from=ui /adc/static/ ./adc/static/
RUN --mount=type=secret,id=proxy_ca if [ -f /run/secrets/proxy_ca ]; then export SSL_CERT_FILE=/run/secrets/proxy_ca; fi; uv sync --frozen --no-dev --no-editable

FROM python:3.12-slim-bookworm
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 ADC_HOME=/var/lib/adc
RUN groupadd --gid 10001 adc && useradd --uid 10001 --gid 10001 --home-dir /var/lib/adc --no-create-home adc && install -d -m 0700 -o adc -g adc /var/lib/adc
COPY --from=build /app/.venv /app/.venv
COPY LICENSE /app/LICENSE
USER adc
EXPOSE 8787
HEALTHCHECK --interval=20s --timeout=4s --start-period=8s --retries=3 CMD ["python","-c","import os,http.client,urllib.parse; c=http.client.HTTPConnection('127.0.0.1',8787,timeout=3); c.request('GET','/healthz',headers={'Host':urllib.parse.urlsplit(os.getenv('ADC_ORIGIN','http://127.0.0.1:8787')).netloc}); assert c.getresponse().status==200"]
ENTRYPOINT ["adc"]
CMD ["serve", "--host", "0.0.0.0"]
