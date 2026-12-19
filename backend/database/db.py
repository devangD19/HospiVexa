from contextlib import contextmanager
import os
from pathlib import Path
import mysql.connector
from dotenv import load_dotenv

# Always load backend/.env regardless of the directory Python is launched from
ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(dotenv_path=ENV_PATH)


def get_db_connection():
    """Create and return a MySQL database connection using environment variables."""
    required_vars = ["DB_HOST", "DB_NAME", "DB_USER"]
    missing = [var for var in required_vars if not os.getenv(var)]
    if os.getenv("DB_PASSWORD") is None:
        missing.append("DB_PASSWORD")

    if missing:
        raise ValueError(
            f"Missing required database environment variable(s): {', '.join(missing)}"
        )

    port_str = os.getenv("DB_PORT", "3306")
    try:
        port = int(port_str)
    except ValueError as exc:
        raise ValueError(
            f"Invalid DB_PORT value '{port_str}'. It must be an integer."
        ) from exc

    return mysql.connector.connect(
        host=os.getenv("DB_HOST"),
        port=port,
        database=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
    )


@contextmanager
def db_cursor(dictionary=True, commit=False):
    """Yield a MySQL cursor and guarantee commit/rollback and cleanup."""
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=dictionary)
    try:
        yield cursor
        if commit:
            connection.commit()
    except Exception:
        if commit:
            connection.rollback()
        raise
    finally:
        cursor.close()
        if connection.is_connected():
            connection.close()
