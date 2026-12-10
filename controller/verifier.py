"""Invoke the independent local verifier in the approved job bundle."""
import subprocess
import sys


def check(approved, name, snapshot, env):
    return subprocess.run([sys.executable, "-B", "-m", "harness.acceptance", name, str(snapshot)],
                          cwd=approved, env=env, timeout=120, capture_output=True, text=True)
