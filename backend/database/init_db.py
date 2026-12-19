from pathlib import Path
from database.db import get_db_connection

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def initialize_database():
    """Execute schema.sql statements to create all required tables if missing."""
    sql_script = SCHEMA_PATH.read_text(encoding="utf-8")
    statements = [stmt.strip() for stmt in sql_script.split(";") if stmt.strip()]

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        for statement in statements:
            cursor.execute(statement)
        connection.commit()

        cursor.execute("SHOW TABLES")
        tables = [row[0] for row in cursor.fetchall()]
        return tables
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


if __name__ == "__main__":
    created_tables = initialize_database()
    print(f"Schema initialized successfully. Tables ({len(created_tables)}):")
    for table_name in created_tables:
        print(f" - {table_name}")
