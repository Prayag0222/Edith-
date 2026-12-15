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
    run_test("Open Calculator")
