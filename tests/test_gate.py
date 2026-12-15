from __future__ import annotations

import itertools
import unittest

from test_platform_mcp.gate import ConfirmationGate, GateError


class GateTests(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        counter = itertools.count(1)
        self.gate = ConfirmationGate(
            secret="s" * 32,
            allowed_tools={"case.read", "case.update", "case.notify"},
            read_only_tools={"case.read"},
            ttl_seconds=60,
            clock=lambda: self.now[0],
            token_factory=lambda: f"token-{next(counter)}",
        )
        self.arguments = {"case_id": "CASE-001", "fields": {"priority": "P1"}}
        self.rollback = {"strategy": "inverse_patch", "artifact": "synthetic-patch"}
        self.preview = self.gate.preview(
            "case.update",
            self.arguments,
            "Update one synthetic case",
            self.rollback,
            "reviewer-synthetic",
        )

    def test_write_requires_preview_and_confirm_is_parameter_bound(self):
        with self.assertRaises(GateError) as read_error:
            self.gate.read("case.update", self.arguments)
        self.assertEqual("PREVIEW_REQUIRED", read_error.exception.code)
        with self.assertRaises(GateError) as mismatch:
            self.gate.confirm(
                self.preview["operation_id"],
                self.preview["confirmation_token"],
                {"case_id": "CASE-001", "fields": {"priority": "P0"}},
                "reviewer-synthetic",
            )
        self.assertEqual("ARGUMENT_MISMATCH", mismatch.exception.code)
        record = self.gate.confirm(
            self.preview["operation_id"],
            self.preview["confirmation_token"],
            self.arguments,
            "reviewer-synthetic",
        )
        self.assertEqual("confirmed", record["status"])

    def test_confirmation_is_one_time_and_expires(self):
        self.gate.confirm(
            self.preview["operation_id"],
            self.preview["confirmation_token"],
            self.arguments,
            "reviewer-synthetic",
        )
        with self.assertRaises(GateError) as reused:
            self.gate.confirm(
                self.preview["operation_id"],
                self.preview["confirmation_token"],
                self.arguments,
                "reviewer-synthetic",
            )
        self.assertEqual("ALREADY_CONSUMED", reused.exception.code)

        expired = self.gate.preview(
            "case.notify",
            {"case_id": "CASE-001"},
            "Send a synthetic notification",
            {"strategy": "none", "reason": "notification only"},
            "reviewer-synthetic",
        )
        self.now[0] += 61
        with self.assertRaises(GateError) as error:
            self.gate.confirm(
                expired["operation_id"],
                expired["confirmation_token"],
                {"case_id": "CASE-001"},
                "reviewer-synthetic",
            )
        self.assertEqual("EXPIRED", error.exception.code)

    def test_actor_must_match_preview(self):
        with self.assertRaises(GateError) as error:
            self.gate.confirm(
                self.preview["operation_id"],
                self.preview["confirmation_token"],
                self.arguments,
                "another-actor",
            )
        self.assertEqual("ACTOR_MISMATCH", error.exception.code)

    def test_read_only_allowlist_and_unknown_tools(self):
        result = self.gate.read("case.read", {"case_id": "CASE-001"})
        self.assertTrue(result["allowed"])
        with self.assertRaises(GateError) as unknown:
            self.gate.read("admin.delete_all", {})
        self.assertEqual("TOOL_NOT_ALLOWED", unknown.exception.code)

    def test_rollback_only_after_execution_and_audit_is_complete(self):
        with self.assertRaises(GateError) as early:
            self.gate.rollback(self.preview["operation_id"])
        self.assertEqual("ROLLBACK_NOT_AVAILABLE", early.exception.code)
        self.gate.confirm(
            self.preview["operation_id"],
            self.preview["confirmation_token"],
            self.arguments,
            "reviewer-synthetic",
        )
        executed = self.gate.execute(self.preview["operation_id"], {"updated": 1})
        self.assertEqual("executed", executed["status"])
        rolled_back = self.gate.rollback(self.preview["operation_id"])
        self.assertEqual("rolled_back", rolled_back["status"])
        events = [event["event"] for event in self.gate.audit_events()]
        self.assertEqual(["previewed", "confirmed", "executed", "rolled_back"], events)


if __name__ == "__main__":
    unittest.main()
