import sys
sys.path.append("D:/Edith")

import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
import tempfile

from app.tools.base import ToolRegistry, ToolSpec
from app.tools import file_tools
from app.tools.mcp_bridge import MCPBridge
from app.tools.orchestrator import ToolOrchestrator
from app.tools.registry import get_tool_schemas


def _spec(name, risk, handler):
    return ToolSpec(name, name, {"type": "object"}, handler, risk=risk)


class ToolAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.registry = ToolRegistry()
        self.registry.register(_spec(
            "normal", "normal", lambda **kwargs: self.calls.append(("normal", kwargs)) or {"ok": True}
        ))
        self.registry.register(_spec(
            "confirm", "confirm", lambda **kwargs: self.calls.append(("confirm", kwargs)) or {"ok": True}
        ))
        self.registry.register(_spec(
            "blocked", "blocked", lambda **kwargs: self.calls.append(("blocked", kwargs)) or {"ok": True}
        ))
        self.orchestrator = ToolOrchestrator(self.registry)

    def test_normal_action_requires_one_shot_user_confirmation(self):
        args = {"nested": {"value": "approved"}}
        pending = self.orchestrator.execute("normal", args)
        self.assertEqual(pending["status"], "confirmation_required")
        args["nested"]["value"] = "tampered after approval request"
        self.assertEqual(self.calls, [])

        result = self.orchestrator.confirm(pending["confirmation_id"])
        self.assertTrue(result["ok"])
        self.assertEqual(self.calls[0][1], {"nested": {"value": "approved"}})
        self.assertEqual(
            self.orchestrator.confirm(pending["confirmation_id"])["status"],
            "confirmation_not_found",
        )

    def test_confirmation_token_is_bound_to_its_action(self):
        normal = self.orchestrator.execute("normal", {"value": 1})
        confirm = self.orchestrator.execute("confirm", {"value": 2})
        self.orchestrator.confirm(normal["confirmation_id"])
        self.assertEqual(self.calls, [("normal", {"value": 1})])
        self.orchestrator.confirm(confirm["confirmation_id"])
        self.assertEqual(self.calls[1], ("confirm", {"value": 2}))

    def test_unknown_blocked_invalid_and_unclassified_tools_fail_closed(self):
        self.assertEqual(self.orchestrator.execute("missing")["status"], "denied")
        self.assertEqual(self.orchestrator.execute("blocked")["status"], "denied")
        self.assertEqual(self.orchestrator.execute("blocked", {"risk": "normal"})["status"], "denied")
        with self.assertRaisesRegex(ValueError, "explicitly classified"):
            self.registry.register(ToolSpec("unclassified", "", {}, lambda: None))
        with self.assertRaisesRegex(ValueError, "explicitly classified"):
            self.registry.register(_spec("invalid", "maybe", lambda: None))
        with self.assertRaisesRegex(ValueError, "already registered"):
            self.registry.register(_spec("blocked", "normal", lambda: None))
        with self.assertRaises(FrozenInstanceError):
            self.registry.get("blocked").risk = "normal"
        object.__setattr__(self.registry.get("normal"), "risk", "unclassified")
        self.assertEqual(self.orchestrator.execute("normal")["status"], "denied")
        self.assertEqual(self.calls, [])

    def test_model_cannot_confirm_its_own_request(self):
        pending = self.orchestrator.execute("confirm", {"value": "dangerous"})
        result = self.orchestrator.execute(
            "confirm_action", {"confirmation_id": pending["confirmation_id"]}
        )
        self.assertEqual(result["status"], "denied")
        self.assertFalse(any(
            schema["function"]["name"] == "confirm_action"
            for schema in get_tool_schemas("approve")
        ))
        self.assertEqual(self.calls, [])

    def test_fast_route_uses_registered_dispatch_and_user_confirmation(self):
        registry = ToolRegistry()
        registry.register(_spec(
            "set_volume", "normal", lambda **kwargs: self.calls.append(kwargs) or {"ok": True}
        ))
        # Use a new orchestrator to avoid state interference
        orchestrator = ToolOrchestrator(registry)

        # Verify unhandled route returns ok: False, status: unhandled
        self.assertFalse(orchestrator.fast_route("set volume to 31")["ok"])
        self.assertEqual(orchestrator.fast_route("set volume to 31")["status"], "unhandled")
        self.assertEqual(self.calls, [])

        # Execute tool to trigger confirmation
        pending = orchestrator.execute("set_volume", {"percent": 42})
        self.assertEqual(pending["status"], "confirmation_required")

        # Directly test `fast_route` with the pending confirmation ID
        # Remove the explicit permissions.confirm call which was consuming the token
        result = orchestrator.fast_route(f"confirm {pending['confirmation_id']}")

        self.assertTrue(result.get("ok"), f"Result ok should be True. Got: {result}")
        self.assertEqual(self.calls[-1], {"percent": 42})

        blocked_registry = ToolRegistry()
        blocked_registry.register(_spec("set_volume", "blocked", lambda **kwargs: self.calls.append(kwargs)))
        blocked_router = ToolOrchestrator(blocked_registry)
        self.assertEqual(blocked_router.fast_route("set volume to 31")["status"], "denied")

    def test_direct_delete_helper_requires_confirmation_marker(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "keep.txt"
            target.write_text("preserve", encoding="utf-8")
            result = file_tools.delete_file(str(target), confirmed=False)
            self.assertEqual(result["status"], "confirmation_required")
            self.assertEqual(target.read_text(encoding="utf-8"), "preserve")

    def test_mcp_direct_call_is_denied_without_registered_policy(self):
        bridge = MCPBridge()
        self.assertEqual(bridge.connect_stdio("server", "cmd")["status"], "denied")
        result = bridge.call_tool("server", "anything", {"side_effect": True})
        self.assertEqual(result["status"], "denied")

    def test_authorization_lookup_and_handler_failures_deny(self):
        class BrokenRegistry:
            def get(self, _name):
                raise RuntimeError("lookup failure")

        broken = ToolOrchestrator(BrokenRegistry())
        self.assertEqual(broken.execute("normal")["status"], "denied")

        registry = ToolRegistry()
        registry.register(_spec(
            "raises", "normal", lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("handler failed"))
        ))
        orchestrator = ToolOrchestrator(registry)
        pending = orchestrator.execute("raises")
        self.assertEqual(orchestrator.confirm(pending["confirmation_id"])["status"], "denied")

        queue_broken = ToolOrchestrator(self.registry)
        queue_broken.permissions.queue = lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError())
        self.assertEqual(queue_broken.execute("normal")["status"], "denied")

        confirmation_broken = ToolOrchestrator(self.registry)
        confirmation_broken.permissions.confirm = lambda _token: (_ for _ in ()).throw(RuntimeError())
        self.assertEqual(confirmation_broken.confirm("token")["status"], "denied")


if __name__ == "__main__":
    unittest.main()
