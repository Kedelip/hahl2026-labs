FROM python:3.12-slim
WORKDIR /opt/lab
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && \
    useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin lab && \
    mkdir /data && chown lab /data
COPY app ./app
USER lab
CMD ["python", "-m", "app.main"]

