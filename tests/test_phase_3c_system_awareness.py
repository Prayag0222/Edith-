import pytest
import time
import threading
from app.core.runtime_state import RuntimeStateManager, runtime_state

def test_runtime_state_resource_status():
    # Test the singleton directly
    rs = RuntimeStateManager()

    rs.update_resource_status(10.5, 20.0)

    snapshot = rs.describe()
    assert snapshot["system_resources"]["cpu_percent"] == 10.5
    assert snapshot["system_resources"]["memory_percent"] == 20.0

def test_runtime_state_extension_status():
    rs = RuntimeStateManager()

    rs.update_extension_status("test-ext", {"active": True})

    snapshot = rs.describe()
    assert snapshot["extensions"]["test-ext"]["active"] is True
