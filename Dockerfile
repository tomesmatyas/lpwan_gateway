FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

RUN addgroup --system django \
    && adduser --system --ingroup django django

COPY --chown=django:django . .
RUN mkdir -p /app/staticfiles && chown django:django /app/staticfiles

USER django

EXPOSE 8000

CMD ["gunicorn", "lpwa_gateway.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3"]