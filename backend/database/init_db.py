from database.migrate import run_migrations


def initialize_database(database=None):
    """Run all versioned migrations idempotently to initialize or upgrade the database."""
    result = run_migrations(database=database)
    return result["tables"]


if __name__ == "__main__":
    result = run_migrations()
    print(f"Schema initialized via migrations. Tables ({len(result['tables'])}):")
    if result["applied"]:
        print("Applied:", ", ".join(result["applied"]))
    if result["skipped"]:
        print("Already applied:", ", ".join(result["skipped"]))
    for table_name in result["tables"]:
        print(f" - {table_name}")
