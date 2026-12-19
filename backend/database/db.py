from contextlib import contextmanager
import hashlib
import threading
import mysql.connector
from mysql.connector import pooling

from config.settings import Config

_pool_lock = threading.Lock()
_pools = {}


def _validate_db_config(database=None):
    target_db = database or Config.DB_NAME
    missing = []
    if not Config.DB_HOST:
        missing.append("DB_HOST")
    if not target_db:
        missing.append("DB_NAME")
    if not Config.DB_USER:
        missing.append("DB_USER")
    if Config.DB_PASSWORD is None:
        missing.append("DB_PASSWORD")
    if missing:
        raise ValueError(
            f"Missing required database environment variable(s): {', '.join(missing)}"
        )
    return target_db


def _get_pool(database=None):
    target_db = _validate_db_config(database)
    pool_key = (Config.DB_HOST, int(Config.DB_PORT), target_db, Config.DB_USER)

    with _pool_lock:
        pool = _pools.get(pool_key)
        if pool is not None:
            return pool

        # Pool names in mysql-connector-python have length limits; hash for uniqueness.
        suffix = hashlib.sha256(f"{pool_key}".encode("utf-8")).hexdigest()[:8]
        pool_name = f"{Config.DB_POOL_NAME}_{suffix}"[:32]
        pool = pooling.MySQLConnectionPool(
            pool_name=pool_name,
            pool_size=Config.DB_POOL_SIZE,
            pool_reset_session=True,
            host=Config.DB_HOST,
            port=int(Config.DB_PORT),
            database=target_db,
            user=Config.DB_USER,
            password=Config.DB_PASSWORD,
            connection_timeout=10,
            autocommit=False,
        )
        _pools[pool_key] = pool
        return pool


def get_server_connection():
    """Create a direct connection to MySQL server without selecting a database."""
    _validate_db_config(database="mysql")
    return mysql.connector.connect(
        host=Config.DB_HOST,
        port=int(Config.DB_PORT),
        user=Config.DB_USER,
        password=Config.DB_PASSWORD,
        connection_timeout=10,
    )


def get_db_connection(database=None):
    """Acquire a MySQL connection from the thread-safe connection pool."""
    pool = _get_pool(database=database)
    return pool.get_connection()


def reset_pools():
    """Clear cached connection pool references (used by tests or config reload)."""
    with _pool_lock:
        _pools.clear()


@contextmanager
def db_cursor(dictionary=True, commit=False, database=None):
    """Yield a pooled MySQL cursor with guaranteed commit/rollback and return-to-pool."""
    connection = get_db_connection(database=database)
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
