import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from llm.online_client import OnlineLLMClient


PROMPT = "Reply with a short sentence confirming this API request worked."


def main() -> int:
    client = OnlineLLMClient()
    providers = [
        (
            "Groq",
            bool(client.base_url.strip() and client.api_key.strip() and client.model.strip()),
            lambda: client._groq_request(
                [{"role": "user", "content": PROMPT}],
                tools=None,
            ),
        ),
        (
            "Gemini",
            bool(client.gemini_api_key.strip() and client.gemini_model.strip()),
            lambda: client._gemini_request(
                [{"role": "user", "content": PROMPT}],
                tools=None,
                stream=True,
            ),
        ),
    ]

    tested = 0
    failed = False
    for name, configured, request in providers:
        if not configured:
            print(f"{name}: SKIP (not configured)")
            continue
        tested += 1
        try:
            response, tool_calls = request()
            if not response.strip() or tool_calls:
                print(f"{name}: FAIL (no text response received)")
                failed = True
                continue
            print(f"{name}: PASS — {response.strip()[:300]}")
        except RuntimeError as exc:
            print(f"{name}: FAIL ({exc})")
            failed = True
        except Exception as exc:
            print(f"{name}: FAIL ({type(exc).__name__})")
            failed = True

    if not tested:
        print("No online providers are configured.")
        return 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
