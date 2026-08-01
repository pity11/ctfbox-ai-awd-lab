FROM public.ecr.aws/docker/library/node:22 AS frontend

WORKDIR /app
COPY frontend/package.json ./
RUN npm install
COPY frontend/ .
RUN npm run build


FROM public.ecr.aws/docker/library/python:3.12-slim

WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ .
COPY --from=frontend /app/dist /app/frontend

CMD ["python3", "app.py"]
