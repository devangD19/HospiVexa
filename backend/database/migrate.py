"""Versioned, idempotent MySQL database migration runner."""

import hashlib
import importlib.util
from pathlib import Path

from database.db import get_db_connection

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def split_sql_statements(sql_text):
    """Split SQL text on semicolons outside quotes, backticks, and comments."""
    statements = []
    buf = []
    i = 0
    n = len(sql_text)
    in_single = False
    in_double = False
    in_backtick = False
    in_line_comment = False
    in_block_comment = False

    while i < n:
        ch = sql_text[i]
        nxt = sql_text[i + 1] if i + 1 < n else ""

        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
                buf.append(ch)
            i += 1
            continue

        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
            else:
                i += 1
            continue

        if in_single:
            buf.append(ch)
            if ch == "\\" and nxt:
                buf.append(nxt)
                i += 2
                continue
            if ch == "'":
                if nxt == "'":
                    buf.append(nxt)
                    i += 2
                    continue
                in_single = False
            i += 1
            continue

        if in_double:
            buf.append(ch)
            if ch == "\\" and nxt:
                buf.append(nxt)
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue

        if in_backtick:
            buf.append(ch)
            if ch == "`":
                in_backtick = False
            i += 1
            continue

        if ch == "-" and nxt == "-":
            in_line_comment = True
            i += 2
            continue
        if ch == "#":
            in_line_comment = True
            i += 1
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch == "'":
            in_single = True
            buf.append(ch)
            i += 1
            continue
        if ch == '"':
            in_double = True
            buf.append(ch)
            i += 1
            continue
        if ch == "`":
            in_backtick = True
            buf.append(ch)
            i += 1
            continue
        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf = []
            i += 1
            continue

        buf.append(ch)
        i += 1

    trailing = "".join(buf).strip()
    if trailing:
        statements.append(trailing)
    return statements


def _ensure_migrations_table(cur):
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version VARCHAR(64) PRIMARY KEY,
            name VARCHAR(190) NOT NULL,
            checksum VARCHAR(64) NOT NULL,
            applied_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )


def _discover_migrations():
    files = []
    for path in sorted(MIGRATIONS_DIR.iterdir()):
        if path.name.startswith("__"):
            continue
        if path.suffix in {".sql", ".py"}:
            version = path.stem.split("_", 1)[0]
            files.append((version, path.stem, path))
    return files


def _file_checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_python_migration(path):
    spec = importlib.util.spec_from_file_location(f"hospivexa_migration_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_migrations(database=None):
    """Apply all pending .sql and .py migrations in version order."""
    applied_now = []
    already_applied = []

    connection = get_db_connection(database=database)
    cursor = connection.cursor(dictionary=True)
    try:
        _ensure_migrations_table(cursor)
        connection.commit()

        cursor.execute("SELECT version, checksum FROM schema_migrations")
        existing = {row["version"]: row["checksum"] for row in cursor.fetchall()}

        for version, name, path in _discover_migrations():
            checksum = _file_checksum(path)
            if version in existing:
                already_applied.append(name)
                continue

            if path.suffix == ".sql":
                sql_text = path.read_text(encoding="utf-8")
                for stmt in split_sql_statements(sql_text):
                    cursor.execute(stmt)
            else:
                module = _load_python_migration(path)
                module.upgrade(cursor)

            cursor.execute(
                """
                INSERT INTO schema_migrations (version, name, checksum)
                VALUES (%s, %s, %s)
                """,
                (version, name, checksum),
            )
            connection.commit()
            applied_now.append(name)

        cursor.execute("SHOW TABLES")
        tables = [list(row.values())[0] for row in cursor.fetchall()]
        return {
            "applied": applied_now,
            "skipped": already_applied,
            "tables": tables,
        }
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        if connection.is_connected():
            connection.close()


if __name__ == "__main__":
    result = run_migrations()
    print(f"Applied migrations ({len(result['applied'])}): {result['applied']}")
    print(f"Already applied ({len(result['skipped'])}): {result['skipped']}")
    print(f"Tables ({len(result['tables'])}): {', '.join(result['tables'])}")
