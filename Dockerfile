FROM node:22-slim AS frontend
WORKDIR /app
COPY package.json pnpm-lock.yaml ./
RUN npm install --global pnpm@10.33.2 && pnpm install --frozen-lockfile
COPY index.html tsconfig.json vite.config.ts postcss.config.mjs playwright.config.ts ./
COPY src ./src
COPY public ./public
RUN pnpm build

FROM python:3.11-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt ./backend/requirements.txt
RUN python -m pip install --no-cache-dir -r backend/requirements.txt
COPY backend/app ./backend/app
COPY backend/main.py ./backend/main.py
COPY --from=frontend /app/dist ./dist
ENV PYTHONPATH=/app/backend PYTHONUNBUFFERED=1 PARITY_DATA_DIR=/data
EXPOSE 8080
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"]
