"""
Celery worker entry point for Hireco distributed scraping.

Run:
    celery -A celery_worker.celery_app worker --loglevel=info --concurrency=4

Or via docker-compose (celery-worker service).
"""
from app.scrapers.tasks import celery_app

if __name__ == "__main__":
    celery_app.start()
