FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /worker
COPY worker.py /worker/worker.py
USER 1000:1000
ENTRYPOINT ["python", "/worker/worker.py"]
