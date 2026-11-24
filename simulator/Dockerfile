FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY server.py ./

RUN addgroup --system simulator \
    && adduser --system --ingroup simulator simulator

USER simulator

EXPOSE 8080

CMD ["python", "server.py"]
