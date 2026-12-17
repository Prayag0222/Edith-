from app.agents.execution_engine import ExecutionEngine
import logging

logging.basicConfig(level=logging.INFO)

def run_test(objective):
    print(f"\n--- Testing: '{objective}' ---")
    engine = ExecutionEngine()
    result = engine.run(objective)
    print(f"Result: {result}")
    return result

if __name__ == "__main__":
    # Test A - Application Name Resolution
    run_test("Open Notepad")
    # Test A - Transcription mistake
    # run_test("Open Note Paid") # This might fail with current Planner

    # Test B - Filesystem
    # run_test("Find the EDS folder inside D drive")

    # Test C/D - File creation/write/read
    # run_test("Create a file named YouTube.txt in D:\Vesper Test")
    # run_test("Write 'VESPER execution test' inside YouTube.txt")
