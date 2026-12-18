# Runtime version matches the pinned dependencies used for local development.
FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
# Label rendering needs a scalable font; remove package indexes to keep the image smaller.
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
# Cache dependency installation until requirements change.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Run requests as an unprivileged user; own /app so collectstatic can create its output.
RUN useradd --create-home app && chown app:app /app
COPY --chown=app:app . .
USER app
# A temporary build-only key allows collectstatic without runtime secrets.
RUN DJANGO_SECRET_KEY=build-only-static-collection python manage.py collectstatic --noinput
# Production serves Django through Gunicorn; Compose development overrides this command.
EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2", "--access-logfile", "-", "--error-logfile", "-"]
