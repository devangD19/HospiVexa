"""Create and migrate the isolated hospital_campaign_test database safely."""

from database.db import get_server_connection
from database.migrate import run_migrations

TEST_DB_NAME = "hospital_campaign_test"


def ensure_test_database():
    """Create hospital_campaign_test if absent and apply all migrations to it."""
    conn = get_server_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            f"CREATE DATABASE IF NOT EXISTS `{TEST_DB_NAME}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )
        conn.commit()
    finally:
        cur.close()
        if conn.is_connected():
            conn.close()

    return run_migrations(database=TEST_DB_NAME)


if __name__ == "__main__":
    result = ensure_test_database()
    print(f"Test database '{TEST_DB_NAME}' ready.")
    print(f"Applied: {result['applied']}")
    print(f"Already applied: {result['skipped']}")
    print(f"Tables ({len(result['tables'])}): {', '.join(result['tables'])}")
