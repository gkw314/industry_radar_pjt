FROM node:22-bookworm-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DJANGO_SETTINGS_MODULE=config.settings_deploy
WORKDIR /app
COPY requirements.txt ./
COPY deploy/requirements.txt deploy/requirements.txt
RUN pip install --no-cache-dir -r deploy/requirements.txt
COPY backend/ backend/
COPY deploy/start.py deploy/start.py
COPY --from=frontend /build/frontend/dist frontend/dist/
RUN useradd --uid 10001 --create-home radar
USER radar
EXPOSE 10000
CMD ["python", "deploy/start.py"]
