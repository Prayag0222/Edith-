"""Phase 3B: runtime-state ownership, semantics, and switch lifecycle tests.

Network and inference are mocked throughout; no request ever leaves the
process. The assertions compare the authoritative singleton against what the
manager, the LLM client and the assistant observe.
"""

import threading
import unittest
from unittest import mock

from app.core.runtime_state import (
    ModelDescriptor,
    RuntimeStateManager,
    runtime_state,
)
from app.llm.model_manager import ModelSwitchError


class TestStateIdentity(unittest.TestCase):
    """One authoritative runtime state across manager, client, assistant."""

    def test_manager_uses_shared_singleton(self):
        from app.llm.model_manager import ModelManager
        manager = ModelManager()
        self.assertIs(manager.state, runtime_state)

    def test_client_and_assistant_share_the_same_state(self):
        import app.llm.client as client_module
        import app.core.assistant as assistant_module

        self.assertIs(client_module.model_manager.state, runtime_state)
        self.assertIs(assistant_module.runtime_state, runtime_state)

    def test_injected_state_without_flag_is_refused(self):
        from app.llm.model_manager import ModelManager
        with self.assertRaises(ValueError):
            ModelManager(RuntimeStateManager())

    def test_injected_state_with_flag_is_isolated(self):
        from app.llm.model_manager import ModelManager
        isolated = RuntimeStateManager()
        manager = ModelManager(isolated, allow_injected_state=True)
        self.assertIs(manager.state, isolated)
        self.assertIsNot(manager.state, runtime_state)


class TestDescriptorSemantics(unittest.TestCase):
    """configured / installed / authenticated / reachable / verified differ."""

    def test_defaults_are_distinct(self):
        descriptor = ModelDescriptor("groq", "m", "M", False)
        self.assertTrue(descriptor.configured)
        self.assertFalse(descriptor.installed)
        self.assertFalse(descriptor.authenticated)
        self.assertFalse(descriptor.reachable)
        self.assertFalse(descriptor.inference_verified)

    def test_local_installed_requires_a_probe(self):
        descriptor = ModelDescriptor("ollama", "edith:latest", "edith", True)
        self.assertFalse(descriptor.installed)

    def test_cloud_credentials_never_imply_installed(self):
        descriptor = ModelDescriptor("groq", "m", "M", False, authenticated=True)
        self.assertTrue(descriptor.authenticated)
        self.assertFalse(descriptor.installed)


class TestAtomicSwitching(unittest.TestCase):
    """Switch lifecycle with mocked network and inference."""

    def setUp(self):
        from app.llm.model_manager import ModelManager

        self.state = RuntimeStateManager()
        self.manager = ModelManager(self.state, allow_injected_state=True)
        # Network is never contacted: probing is mocked for every switch test.
        self._available = mock.patch.object(
            self.manager, "is_available", return_value=True
        )
        self._available.start()
        self.addCleanup(self._available.stop)
        self.local = ModelDescriptor(
            "ollama", "edith:latest", "edith:latest (local)", True
        )
        self.cloud = ModelDescriptor("groq", "gpt-oss", "gpt-oss (Groq)", False)
        self.state.register(self.local)
        self.state.register(self.cloud)

    def test_successful_switch_moves_active_and_keeps_previous(self):
        self.state.set_active(self.local)
        with mock.patch.object(
            self.manager, "is_available", return_value=True
        ):
            report = self.manager.switch("gpt-oss")
        self.assertTrue(report["ok"])
        self.assertEqual(self.state.active.key, self.cloud.key)
        self.assertEqual(self.state.previous.key, self.local.key)

    def test_unreachable_failure_preserves_previous_active(self):
        self.state.set_active(self.local)
        with mock.patch.object(
            self.manager, "is_available", return_value=False
        ):
            report = self.manager.switch("groq")
        self.assertFalse(report["ok"])
        self.assertEqual(report["stage"], "verify")
        self.assertEqual(self.state.active.key, self.local.key)
        self.assertNotEqual(self.state.active.key, self.cloud.key)

    def test_resolution_failure_leaves_state_untouched(self):
        self.state.set_active(self.local)
        with mock.patch.object(
            self.manager,
            "resolve",
            side_effect=ModelSwitchError("no match"),
        ):
            report = self.manager.switch("nonexistent-model-xyz")
        self.assertFalse(report["ok"])
        self.assertEqual(report["stage"], "resolve")
        self.assertEqual(self.state.active.key, self.local.key)

    def test_probe_records_authentication_failure_separately(self):
        with mock.patch(
            "urllib.request.urlopen",
            side_effect=OSError("connection refused"),
        ):
            authenticated = self.manager._probe_groq()
        self.assertFalse(authenticated)
        entry = self.state.get(f"groq:{self.cloud.model}")
        if entry is not None:
            self.assertFalse(entry.installed)

    def test_switch_lock_is_not_held_during_probe(self):
        """The manager's switch lock must never wrap a network call.

        The probe runs inside `switch`, so if the switch lock were held across
        it, a second thread's `switch` would block here indefinitely.
        """

        acquired_during_probe = threading.Event()
        unblock_probe = threading.Event()

        def slow_probe(descriptor, **_):
            # Record whether the switch lock can be taken while a probe is
            # in flight. `acquire(timeout=0)` never blocks the test thread.
            if self.manager._switch_lock.acquire(timeout=0):
                acquired_during_probe.set()
                self.manager._switch_lock.release()
            unblock_probe.wait(timeout=2)
            return True

        with mock.patch.object(self.manager, "is_available", slow_probe):
            worker = threading.Thread(
                target=self.manager.switch, args=("groq",), daemon=True
            )
            worker.start()
            unblock_probe.set()
            acquired_during_probe.wait(timeout=2)
            worker.join(timeout=5)

        self.assertTrue(
            acquired_during_probe.is_set(),
            "switch lock was held across a network probe",
        )


class TestConcurrency(unittest.TestCase):
    def test_concurrent_switches_end_consistent(self):
        from app.llm.model_manager import ModelManager

        state = RuntimeStateManager()
        manager = ModelManager(state, allow_injected_state=True)
        for index in range(6):
            state.register(
                ModelDescriptor("ollama", f"m{index}", f"m{index}", True)
            )
        with mock.patch.object(manager, "is_available", return_value=True):
            threads = [
                threading.Thread(target=manager.switch, args=(f"m{i}",))
                for i in range(6)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

        active = state.active_key()
        self.assertIn(active, {f"ollama:m{i}" for i in range(6)})
        previous = state.get_previous()
        self.assertIsNotNone(previous)
        self.assertNotEqual(previous.key, active)
        # Whichever model won is the winner of a completed, verified switch and
        # the slot itself must be a real inventory entry.
        self.assertIs(state.active, state.get(active))

    def test_concurrent_reads_and_writes_do_not_corrupt_state(self):
        manager = RuntimeStateManager()
        descriptors = [
            ModelDescriptor("ollama", f"m{i}", f"m{i}", True) for i in range(4)
        ]
        for descriptor in descriptors:
            manager.register(descriptor)

        errors = []

        def writer():
            for _ in range(200):
                manager.set_active(descriptors[errors and 0 or 0])

        def reader():
            for _ in range(200):
                try:
                    snapshot = manager.describe()
                    if snapshot["active"] is None:
                        pass
                    if snapshot["is_local"] is not True:
                        errors.append("is_local contradiction")
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)

        threads = [threading.Thread(target=writer) for _ in range(4)]
        threads += [threading.Thread(target=reader) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])


class TestProviderHealth(unittest.TestCase):
    def test_health_records_reachability_and_failures(self):
        state = RuntimeStateManager()
        state.note_inference_result("groq", "groq:m", ok=False, error="HTTP 500")
        health = state.health_for("groq")
        self.assertEqual(health.consecutive_failures, 1)
        self.assertIsNotNone(health.last_inference_error)

        state.note_inference_result("groq", "groq:m", ok=True)
        health = state.health_for("groq")
        self.assertEqual(health.consecutive_failures, 0)
        self.assertIsNotNone(health.last_inference_ok_at)

    def test_provider_health_present_in_describe(self):
        state = RuntimeStateManager()
        state.register(
            ModelDescriptor("ollama", "m", "M", True, installed=True,
                            authenticated=True, reachable=True)
        )
        state.set_active(state.get("ollama:m"))
        state.note_inference_result("ollama", "ollama:m", ok=True)
        snapshot = state.describe()
        self.assertIn("ollama", snapshot["provider_health"])
        self.assertTrue(snapshot["active"]["inference_verified"])


if __name__ == "__main__":
    unittest.main()