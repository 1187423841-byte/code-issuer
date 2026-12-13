FROM python:3.11-slim

WORKDIR /app
COPY app/ ./app/
COPY static/ ./static/
COPY config.json ./
RUN mkdir -p data

ENV HOST=0.0.0.0
ENV PORT=8791

EXPOSE 8791
CMD ["python", "app/server.py"]
