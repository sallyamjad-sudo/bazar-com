
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY services/catalog/ ./services/catalog/

EXPOSE 5001

CMD ["python", "services/catalog/app.py"]
