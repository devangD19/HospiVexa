import sys
from database.db import get_db_connection

connection = None
try:
    connection = get_db_connection()

    if connection.is_connected():
        print("MySQL Database Connected Successfully!")

except Exception as e:
    print("Database Connection Failed:", e)
    sys.exit(1)

finally:
    if connection is not None and connection.is_connected():
        connection.close()
