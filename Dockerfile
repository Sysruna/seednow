# syntax=docker/dockerfile:1
FROM python:3.15-slim AS build

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY pyproject.toml README.md LICENSE DATA-LICENSE.md ./
COPY schemas ./schemas
COPY src ./src
COPY entities ./entities

RUN python -m pip install . \
    && python -m seednow.cli build --entities entities --out /app/dist

FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SEEDNOW_DATA_DIR=/app/dist \
    SEEDNOW_HOST=0.0.0.0 \
    SEEDNOW_PORT=8080

WORKDIR /app
RUN useradd --system --uid 10001 --create-home seednow

COPY --from=build /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=build /usr/local/bin/seednow /usr/local/bin/seednow
COPY --from=build /app/schemas /app/schemas
COPY --from=build /app/dist /app/dist

USER seednow
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python -c "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/health',timeout=3).status==200 else 1)"

CMD ["seednow", "serve", "--data-dir", "/app/dist", "--host", "0.0.0.0", "--port", "8080"]
