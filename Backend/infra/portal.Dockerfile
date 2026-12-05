# Build context: repo root.  docker build -f Backend/infra/portal.Dockerfile .
FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir "fastapi>=0.115" "uvicorn[standard]>=0.30" "python-multipart>=0.0.9"
COPY Backend/portal-mock/portal.py ./
EXPOSE 8080
CMD ["uvicorn", "portal:app", "--host", "0.0.0.0", "--port", "8080"]
