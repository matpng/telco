FROM python:3.12-slim
WORKDIR /app
COPY server.py .
RUN useradd -u 10001 -m gateway && mkdir /data && chown gateway /data && chmod 700 /data
USER gateway
ENV DATA_DIR=/data PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python","server.py"]
