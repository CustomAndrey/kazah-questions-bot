FROM python:3.11-slim
WORKDIR /app
COPY main.py .
RUN mkdir -p /app/data
ENV PYTHONUNBUFFERED=1
CMD ["python", "main.py"]
