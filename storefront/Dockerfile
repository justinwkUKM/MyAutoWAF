FROM python:3.12-slim
WORKDIR /store
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .
COPY public public
USER 10001
ENV PORT=8080
CMD ["sh", "-c", "exec python -m uvicorn app:app --host 0.0.0.0 --port \"$PORT\" --no-access-log --no-proxy-headers"]
