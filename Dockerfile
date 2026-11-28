# Stage 1: build the Studio (React)
FROM node:20-slim AS studio
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: backend + Manim
FROM python:3.11-slim
WORKDIR /app/backend

RUN apt-get update && apt-get install -y \
    libcairo2-dev ffmpeg texlive texlive-latex-extra texlive-fonts-extra \
    texlive-latex-recommended texlive-science tipa libpango1.0-dev pkg-config curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv
COPY backend/requirements.txt backend/pyproject.toml ./
RUN uv pip install --system -r requirements.txt

COPY backend/ ./
COPY --from=studio /frontend/dist /app/frontend/dist
RUN mkdir -p /app/media/jobs

EXPOSE 5000
ENV PYTHONUNBUFFERED=1 PORT=5000
CMD ["python", "-m", "p2l.api.main"]
