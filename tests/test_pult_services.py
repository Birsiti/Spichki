import subprocess
import unittest
from unittest.mock import patch
from admin.pult_services import unit_status


class TestPultServices(unittest.TestCase):
    @patch("admin.pult_services.subprocess.run")
    def test_timer(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "NextElapseUSecRealtime=Fri 2026-12-04 04:00:00 UTC\nLoadState=loaded\nActiveState=active\n", "")
        self.assertEqual(unit_status("x.timer"), {"active": True, "next": "2026-12-04T04:00:00+00:00"})

    @patch("admin.pult_services.subprocess.run")
    def test_unknown(self, run):
        run.return_value = subprocess.CompletedProcess([], 1, "LoadState=not-found\n", "")
        self.assertEqual(unit_status("x.timer"), {"active": None, "next": None})

    @patch("admin.pult_services.subprocess.run")
    def test_inactive(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "LoadState=loaded\nActiveState=inactive\nNextElapseUSecRealtime=\n", "")
        self.assertEqual(unit_status("x.timer"), {"active": False, "next": None})


if __name__ == "__main__":
    unittest.main()
