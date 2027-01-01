FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY scripts ./scripts
COPY sql ./sql
RUN mkdir -p reports models
EXPOSE 8000
CMD ["python", "scripts/run_all.py", "--no-seed", "--serve"]
