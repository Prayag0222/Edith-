import json
import urllib.error
import urllib.request

from app.core.config import settings


class OnlineLLMClient:
    def __init__(self):
        self.base_url = settings.ONLINE_API_BASE_URL
        self.api_key = settings.ONLINE_API_KEY
        self.model = settings.ONLINE_MODEL
        self.timeout = settings.ONLINE_TIMEOUT_SECONDS

    def is_configured(self) -> bool:
        return bool(
            self.base_url.strip()
            and self.api_key.strip()
            and self.model.strip()
        )

    def generate_stream(self, messages: list[dict]):
        if not self.is_configured():
            raise RuntimeError("Online LLM is not configured")

        url = self.base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
        }
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(
                request,
                timeout=self.timeout,
            ) as response:
                for raw_line in response:
                    line = raw_line.decode("utf-8").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data or data == "[DONE]":
                        break
                    event = json.loads(data)
                    if "error" in event:
                        raise RuntimeError(event["error"])
                    choices = event.get("choices") or []
                    if not choices:
                        continue
                    content = choices[0].get("delta", {}).get("content", "")
                    if content:
                        yield content
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"Online HTTP error {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Online request failed: {exc}") from exc
