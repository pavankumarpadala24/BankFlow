FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir pika==1.3.2 && mkdir /data && chown 10001:10001 /data
COPY review.py broker.py events.json transfer.json ./
USER 10001:10001
ENV PYTHONDONTWRITEBYTECODE=1
CMD ["python", "review.py"]
