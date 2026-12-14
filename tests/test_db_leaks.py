import sqlite3
import pytest
from app.memory.database import get_connection

def test_db_connection_closure():
    # Attempt to open and close a connection to see if it causes issues or warnings
    try:
        conn = get_connection()
        conn.close()
        assert True
    except Exception as e:
        pytest.fail(f"Connection failed: {e}")

# This might not trigger ResourceWarning directly without specific configuration,
# but it verifies basic connectivity functionality after the schema fix.
