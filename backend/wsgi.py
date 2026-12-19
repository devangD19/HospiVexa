"""Production WSGI entrypoint for Gunicorn (Linux) or Waitress (Windows).

Runs the web API WITHOUT the embedded scheduler thread so `backend/worker.py`
acts as the single supervised dispatcher process.

Examples:
    Linux (Gunicorn):
        gunicorn -w 2 -b 127.0.0.1:5000 --access-logfile - --error-logfile - wsgi:app

    Windows (Waitress):
        waitress-serve --listen=127.0.0.1:5000 wsgi:app
"""

from app import create_app

app = create_app(start_scheduler=False)
