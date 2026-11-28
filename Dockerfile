FROM node:22-alpine AS client
WORKDIR /ui
COPY web/package*.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /atlas
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY flood ./flood
COPY data ./data
COPY outputs ./outputs
COPY --from=client /ui/dist ./web/dist
EXPOSE 8000
CMD ["python","-m","uvicorn","flood.api:app","--host","0.0.0.0","--port","8000"]
