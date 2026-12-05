"""Read-only service status for the VPS dashboard (no service control)."""
import os
import re
import subprocess
from datetime import datetime


def unit_status(unit):
    try:
        result = subprocess.run(
            ["systemctl", "--user", "show", unit, "-p", "LoadState", "-p", "ActiveState", "-p", "NextElapseUSecRealtime"],
            capture_output=True, text=True, timeout=2, env=dict(os.environ, LC_ALL="C", TZ="UTC"),
        )
        fields = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        if result.returncode or fields.get("LoadState") != "loaded":
            return {"active": None, "next": None}
        stamp = fields.get("NextElapseUSecRealtime", "")
        match = re.search(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (?:UTC|GMT|\+00(?::?00)?)$", stamp)
        next_at = datetime.fromisoformat(match.group(1)).isoformat() + "+00:00" if match else None
        return {"active": fields.get("ActiveState") == "active", "next": next_at}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"active": None, "next": None}
