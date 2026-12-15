FROM node:22-alpine AS frontend
WORKDIR /build
COPY web/frontend/package*.json ./
RUN npm ci
COPY web/frontend/ ./
RUN npm test && npm run build

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LLM_TRON_HOST=0.0.0.0 LLM_TRON_DATA_DIR=/data
WORKDIR /app
COPY web/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY web/llmtron /app/llmtron
COPY --from=frontend /build/dist /app/static
EXPOSE 8765
CMD ["python", "-m", "llmtron.gateway"]
