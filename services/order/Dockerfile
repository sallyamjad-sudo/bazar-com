
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY services/order/ ./services/order/

EXPOSE 5002

CMD ["python", "services/order/app.py"]
