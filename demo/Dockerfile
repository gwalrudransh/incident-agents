# One image for all demo services; docker-compose picks the module to run.
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt /app/demo/requirements.txt
RUN pip install --no-cache-dir -r /app/demo/requirements.txt
COPY . /app/demo
ENV PYTHONUNBUFFERED=1
