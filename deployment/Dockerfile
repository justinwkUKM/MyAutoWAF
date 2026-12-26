FROM python:3.12-slim
WORKDIR /lab
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py shop.html ./
USER 10001
ENTRYPOINT ["python", "-m", "uvicorn", "--host", "0.0.0.0", "--no-access-log", "--no-proxy-headers", "--no-date-header", "--no-server-header"]
