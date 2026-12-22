"""Check subprocess teardown even in environments that restrict process listings."""

import os
import subprocess


def pid_is_running(pid: int) -> bool:
    try:
        state = subprocess.run(
            ["ps", "-p", str(pid), "-o", "stat="],
            text=True,
            capture_output=True,
            check=False,
            timeout=5,
        ).stdout.strip()
    except PermissionError:
        # Signal zero checks existence without sending a signal to the child.
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True
    return bool(state) and not state.startswith("Z")
