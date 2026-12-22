FROM node:22-alpine AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --system --create-home twiggy
COPY backend/ backend/
COPY data/ data/
COPY --from=ui /ui/static frontend/static
COPY frontend/index.html frontend/
USER twiggy
ENV APP_ENV=production PYTHONDONTWRITEBYTECODE=1
EXPOSE 8000
CMD ["python","-m","uvicorn","backend.main:app","--host","0.0.0.0","--port","8000","--no-access-log"]
