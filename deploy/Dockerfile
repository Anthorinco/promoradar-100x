FROM python:3.14-slim

WORKDIR /app
COPY promoradar /app/promoradar
RUN mkdir -p /app/data

ENV PYTHONUNBUFFERED=1
CMD ["python3", "-m", "promoradar", "bot"]
