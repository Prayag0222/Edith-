# Behaviour: Test application launch (Calculator) and process verification (existence and termination).
# Module under test: app.tools.system_tools.open_application.
# Existing test files: No specific runtime test for this.
# User Instruction: "Calculator did not actually open. ... Trace the exact request path... Implement the necessary correction... Then test: ... Verify both processes."

from app.tools.system_tools import open_application
import logging
import time
import psutil

logging.basicConfig(level=logging.INFO)

# Test 1: Open Calculator
print("--- Launching Calculator ---")
result = open_application("calculator")
print(f"Result: {result}")
time.sleep(2) # Give it a moment to launch

# Verification: Check if calc.exe is running
found = False
for proc in psutil.process_iter(["name"]):
    if "calc" in proc.info["name"].lower():
        print(f"Process found: {proc.info['name']} (PID: {proc.pid})")
        found = True
        break
if not found:
    print("FAILURE: Calculator process not found!")
else:
    print("SUCCESS: Calculator process found.")

# Close it
print("\n--- Closing Calculator ---")
for proc in psutil.process_iter(["name"]):
    if "calc" in proc.info["name"].lower():
        proc.terminate()
        print(f"Terminated: {proc.info['name']} (PID: {proc.pid})")

# Verify closure
time.sleep(1)
found = False
for proc in psutil.process_iter(["name"]):
    if "calc" in proc.info["name"].lower():
        found = True
        break
if found:
    print("FAILURE: Calculator process still running!")
else:
    print("SUCCESS: Calculator process closed.")
