import importlib.util
import os
import unittest
from unittest import mock

SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "scripts",
    "bluetooth-agent.py",
)
spec = importlib.util.spec_from_file_location("bluetooth_agent", SCRIPT)
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)


class AgentTests(unittest.TestCase):
    def test_clean_removes_markup_shaped_control_characters(self):
        self.assertEqual(
            agent.clean("Spe\u200baker <img src=x>\nphone", 80),
            "Speaker <img src=x> phone",
        )

    def test_clean_bounds_length(self):
        self.assertEqual(agent.clean("x" * 200, 20), "x" * 20)

    def test_pin_validation(self):
        self.assertEqual(agent.validate("pin", "1234"), "1234")
        with self.assertRaises(ValueError):
            agent.validate("pin", "12345678901234567")
        with self.assertRaises(ValueError):
            agent.validate("pin", "12\n34")

    def test_passkey_validation(self):
        self.assertEqual(int(agent.validate("passkey", "000123")), 123)
        with self.assertRaises(ValueError):
            agent.validate("passkey", "1234567")
        with self.assertRaises(ValueError):
            agent.validate("passkey", "12ab")

    def test_confirmation_has_no_return_value(self):
        self.assertIsNone(agent.validate("confirm", ""))

    def test_just_works_code_is_auto_confirmed(self):
        self.assertTrue(agent.is_just_works_code(0))
        self.assertTrue(agent.is_just_works_code("000000"))
        self.assertFalse(agent.is_just_works_code(123456))
        self.assertFalse(agent.is_just_works_code(None))

    def test_concurrent_pairing_requests_are_rejected_without_extra_callbacks(self):
        emitted = []
        scheduled = []
        errors = []
        agent._pending.clear()
        with mock.patch.object(agent, "device_info", return_value=("Device", "00:00:00:00:00:00")), \
                mock.patch.object(agent, "emit", side_effect=emitted.append), \
                mock.patch.object(agent.GLib, "timeout_add", side_effect=lambda *args: scheduled.append(args) or 1):
            agent.ask("pin", "/org/bluez/hci0/dev_X", lambda *args: None, lambda error: None)
            agent.ask("confirm", "/org/bluez/hci0/dev_Y", lambda *args: None, errors.append, code="123456")
        self.assertEqual(len(agent._pending), agent.MAX_PENDING_REQUESTS)
        self.assertEqual(len(scheduled), agent.MAX_PENDING_REQUESTS)
        self.assertEqual(len(emitted), agent.MAX_PENDING_REQUESTS)
        self.assertEqual(len(errors), 1)
        self.assertIn("Another pairing request is in progress", str(errors[0]))
        agent._pending.clear()

    def test_message_is_one_json_line(self):
        captured = []
        old = agent.sys.stdout
        agent.sys.stdout = type("Out", (), {
            "write": lambda self, text: captured.append(text),
            "flush": lambda self: None,
        })()
        try:
            agent.emit({"type": "done", "id": "abc"})
        finally:
            agent.sys.stdout = old
        self.assertEqual(captured, ['{"type":"done","id":"abc"}\n'])


if __name__ == "__main__":
    unittest.main()
