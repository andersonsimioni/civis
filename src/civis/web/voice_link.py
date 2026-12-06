"""
Links from the Streamlit app to the voice gateway (civis.voice.gateway).

`ensure_voice_gateway()` checks /health and, if nothing answers, starts
`python -m civis voice` in the background once per Streamlit process, so a
trainee never has to open a second terminal. URLs come from env vars:
    CIVIS_VOICE_URL  (default http://127.0.0.1:8602)
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from urllib.parse import quote, urlencode

import httpx

DEFAULT_VOICE_URL = "http://127.0.0.1:8602"
HEALTH_TIMEOUT_S = 0.6
# How long the first click may wait for a freshly spawned gateway to answer.
STARTUP_WAIT_S = 8.0
STARTUP_POLL_S = 0.4

# Cache the health result so the landing does not pay a timeout on every rerun.
HEALTH_CACHE_S = 15.0

_spawned_process: subprocess.Popen | None = None
_last_health: tuple[float, bool] | None = None


def autostart_enabled() -> bool:
    """
    Spawning a server from inside AppTest would leak processes across the
    suite, so autostart is off under pytest and when CIVIS_VOICE_AUTOSTART=0.
    """
    return os.environ.get("CIVIS_VOICE_AUTOSTART", "1") != "0" and "pytest" not in sys.modules


def warm_up_voice_gateway() -> None:
    """Cheap, cached, non-blocking: make sure the gateway is (being) started."""
    global _last_health
    if not autostart_enabled():
        return
    now = time.monotonic()
    if _last_health and now - _last_health[0] < HEALTH_CACHE_S:
        return
    _last_health = (now, ensure_voice_gateway(wait=False))


def voice_base_url() -> str:
    return os.environ.get("CIVIS_VOICE_URL", DEFAULT_VOICE_URL).rstrip("/")


def voice_session_url(scenario_id: str, *, ticket_code: str | None = None) -> str:
    """Booth URL for one scenario, e.g. http://127.0.0.1:8602/voz/<id>?ticket=P-007."""
    query = {"ticket": ticket_code} if ticket_code else {}
    agent = os.environ.get("CIVIS_AGENT_NAME")
    if agent:
        query["agent"] = agent
    suffix = f"?{urlencode(query)}" if query else ""
    return f"{voice_base_url()}/voz/{quote(scenario_id)}{suffix}"


def gateway_is_up() -> bool:
    try:
        return httpx.get(f"{voice_base_url()}/health", timeout=HEALTH_TIMEOUT_S).status_code == 200
    except httpx.HTTPError:
        return False


def ensure_voice_gateway(wait: bool = False) -> bool:
    """
    Return True when the gateway answers. Starts it once if it is down;
    with wait=True, blocks up to STARTUP_WAIT_S for it to come up.
    """
    global _spawned_process
    if gateway_is_up():
        return True
    if _spawned_process is None or _spawned_process.poll() is not None:
        port = voice_base_url().rsplit(":", 1)[-1].split("/")[0]
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        _spawned_process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            [sys.executable, "-m", "civis", "voice", "--port", port],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creation_flags,
        )
    if not wait:
        return False
    deadline = time.monotonic() + STARTUP_WAIT_S
    while time.monotonic() < deadline:
        if gateway_is_up():
            return True
        time.sleep(STARTUP_POLL_S)
    return False
