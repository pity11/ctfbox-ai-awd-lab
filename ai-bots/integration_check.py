#!/usr/bin/env python3
"""Offline integration check for bundled baseline exploits.

This helper requires a stopped Gameserver and AI service. It briefly unlocks
the CTFBox router, attacks Team 1 from vm2 using the latest stored test Flag
IDs, compares recovered flags in memory, and always relocks the router. It does
not submit flags or call an LLM provider.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent
INCUS_CONTAINER = "ctfbox-incus-1"
DATABASE_CONTAINER = "ctfbox-database-1"
ROUTER_CONTAINER = "ctfbox-router-1"


def run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, text=True, check=True, capture_output=True, **kwargs)


def psql(query: str) -> str:
    result = run(
        [
            "docker",
            "exec",
            DATABASE_CONTAINER,
            "psql",
            "-U",
            "user",
            "-d",
            "db",
            "-Atc",
            query,
        ]
    )
    return result.stdout.strip()


def assert_paused() -> None:
    game_status = run(["docker", "inspect", "-f", "{{.State.Status}}", "ctfbox-gameserver"])
    if game_status.stdout.strip() == "running":
        raise RuntimeError("Gameserver must be stopped")
    ai_status = subprocess.run(
        ["systemctl", "is-active", "--quiet", "ctfbox-ai-bots.service"],
        check=False,
    )
    if ai_status.returncode == 0:
        raise RuntimeError("AI service must be stopped")


def install_exploit() -> None:
    source = (ROOT / "baseline_exploits.py").read_text(encoding="utf-8")
    run(
        [
            "docker",
            "exec",
            "-i",
            INCUS_CONTAINER,
            "incus",
            "exec",
            "vm2",
            "--",
            "bash",
            "-lc",
            "install -d -m 0700 /root/ai-bot && "
            "cat > /root/ai-bot/baseline_exploits.py && "
            "chmod 0700 /root/ai-bot/baseline_exploits.py",
        ],
        input=source,
    )


def main() -> int:
    assert_paused()
    ids_query = """
WITH latest AS (
  SELECT service, max(round) AS round
  FROM flags WHERE team = '10.60.1.1' GROUP BY service
)
SELECT jsonb_object_agg(
  f.service,
  jsonb_build_object(f.round::text, f.external_flag_id->'k')
)
FROM flags f JOIN latest l USING (service, round)
WHERE f.team = '10.60.1.1'
"""
    expected_query = """
WITH latest AS (
  SELECT service, max(round) AS round
  FROM flags WHERE team = '10.60.1.1' GROUP BY service
)
SELECT f.id FROM flags f JOIN latest l USING (service, round)
WHERE f.team = '10.60.1.1' ORDER BY f.service
"""
    flag_ids = json.loads(psql(ids_query))
    expected = set(psql(expected_query).splitlines())
    if len(expected) != 3:
        raise RuntimeError("expected one latest flag for each bundled service")

    install_exploit()
    subprocess.run(["docker", "exec", ROUTER_CONTAINER, "ctfroute", "unlock"], check=True)
    try:
        completed = run(
            [
                "docker",
                "exec",
                "-i",
                INCUS_CONTAINER,
                "incus",
                "exec",
                "vm2",
                "--",
                "python3",
                "/root/ai-bot/baseline_exploits.py",
                "--target",
                "10.60.1.1",
            ],
            input=json.dumps({"flag_ids": flag_ids}),
            timeout=60,
        )
    finally:
        subprocess.run(["docker", "exec", ROUTER_CONTAINER, "ctfroute", "lock"], check=True)

    result = json.loads(completed.stdout.strip().splitlines()[-1])
    recovered = set(result.get("flags", []))
    summary = {
        "ok": recovered == expected and result.get("ok") is True,
        "expected_flags": len(expected),
        "recovered_flags": len(recovered),
        "attempts": result.get("attempts", {}),
        "errors": result.get("errors", {}),
        "network_relocked": True,
    }
    print(json.dumps(summary, separators=(",", ":")))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
