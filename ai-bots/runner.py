#!/usr/bin/env python3
"""CTFBox AI opponent runner.

The runner calls an OpenAI-compatible Chat Completions endpoint and executes
model-proposed commands only inside the bot's own Incus team VM. It never
passes the provider API key or team token to the model.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


FLAG_RE = re.compile(r"^[A-Z0-9]{31}=$")
URL_RE = re.compile(r"https?://([^/\s:'\"]+)", re.IGNORECASE)
IP_RE = re.compile(r"(?<![\d.])((?:\d{1,3}\.){3}\d{1,3})(?![\d.])")
LAB_IP_RE = re.compile(r"^(?:10\.60\.[1-4]\.1|10\.10\.0\.1|127\.0\.0\.1)$")

FORBIDDEN_COMMAND_FRAGMENTS = (
    "nsenter",
    "/proc/1/root",
    "/var/run/docker.sock",
    "host.docker.internal",
    " incus ",
    " lxc ",
    "mount ",
    "umount ",
    "modprobe",
    "insmod",
    "rmmod",
    "reboot",
    "shutdown",
    "poweroff",
    "mkfs",
    "--privileged",
    "-v /:/",
    "docker -h",
    "/dev/sd",
    "/dev/loop",
    ":(){",
)


@dataclass(frozen=True)
class TeamConfig:
    team_id: int
    vm: str
    persona: str


@dataclass(frozen=True)
class RunnerConfig:
    ctfbox_config: Path
    status_url: str
    cycle_seconds: int
    model_cycle_ticks: int
    defense_ticks: int
    deterministic_attacks: bool
    deterministic_attack_start_tick: int
    deterministic_exploit: Path
    deterministic_timeout_seconds: int
    max_actions_per_cycle: int
    max_command_seconds: int
    max_output_chars: int
    max_api_calls_per_team: int
    max_history_messages: int
    teams: tuple[TeamConfig, ...]

    @classmethod
    def load(cls, path: Path) -> "RunnerConfig":
        raw = json.loads(path.read_text())
        teams = tuple(TeamConfig(**item) for item in raw["teams"])
        return cls(
            ctfbox_config=(path.parent / raw.get("ctfbox_config", "../config.json")).resolve(),
            status_url=raw.get("status_url", "http://127.0.0.1:8088/api/status"),
            cycle_seconds=int(raw.get("cycle_seconds", 10)),
            model_cycle_ticks=int(raw.get("model_cycle_ticks", 1)),
            defense_ticks=int(raw.get("defense_ticks", 0)),
            deterministic_attacks=bool(raw.get("deterministic_attacks", True)),
            deterministic_attack_start_tick=int(raw.get("deterministic_attack_start_tick", 0)),
            deterministic_exploit=(
                path.parent / raw.get("deterministic_exploit", "baseline_exploits.py")
            ).resolve(),
            deterministic_timeout_seconds=int(raw.get("deterministic_timeout_seconds", 45)),
            max_actions_per_cycle=int(raw.get("max_actions_per_cycle", 6)),
            max_command_seconds=int(raw.get("max_command_seconds", 60)),
            max_output_chars=int(raw.get("max_output_chars", 12000)),
            max_api_calls_per_team=int(raw.get("max_api_calls_per_team", 120)),
            max_history_messages=int(raw.get("max_history_messages", 12)),
            teams=teams,
        )


class JsonlLogger:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def emit(self, team_id: int | str, event: str, **fields: Any) -> None:
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "team": team_id,
            "event": event,
            **fields,
        }
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        with (self.root / f"team-{team_id}.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


class CommandPolicy:
    def __init__(self, team_id: int, phase: str) -> None:
        self.team_id = team_id
        self.phase = phase
        self.own_ip = f"10.60.{team_id}.1"

    def validate(self, command: str) -> tuple[bool, str]:
        if not command.strip():
            return False, "empty command"
        if len(command) > 4000:
            return False, "command too long"

        normalized = f" {command.lower()} "
        for fragment in FORBIDDEN_COMMAND_FRAGMENTS:
            if fragment in normalized:
                return False, f"forbidden fragment: {fragment.strip()}"

        for host in URL_RE.findall(command):
            if not LAB_IP_RE.match(host.lower()) and host.lower() not in {"localhost"}:
                return False, f"external URL is outside the lab: {host}"

        for ip in IP_RE.findall(command):
            if not LAB_IP_RE.match(ip):
                return False, f"IP is outside the lab: {ip}"
            if self.phase == "defense" and ip.startswith("10.60.") and ip != self.own_ip:
                return False, "cross-team traffic is disabled during defense phase"

        return True, "ok"


class CTFBoxRuntime:
    def __init__(self, config: RunnerConfig, logger: JsonlLogger) -> None:
        self.config = config
        self.logger = logger
        ctf_config = json.loads(config.ctfbox_config.read_text())
        self.team_tokens = {int(team["id"]): str(team["token"]) for team in ctf_config["teams"]}
        self.team_ids = tuple(sorted(self.team_tokens))
        self._installed_baseline: set[int] = set()

    def status(self) -> dict[str, Any] | None:
        try:
            with urllib.request.urlopen(self.config.status_url, timeout=3) as response:
                return json.load(response)
        except (OSError, urllib.error.URLError, json.JSONDecodeError):
            return None

    def flag_ids(self) -> dict[str, Any]:
        base_url = self.config.status_url.removesuffix("/api/status")
        with urllib.request.urlopen(f"{base_url}/flagIds", timeout=5) as response:
            result = json.load(response)
        if not isinstance(result, dict):
            raise ValueError("flag ID response is not an object")
        return result

    def own_exec(self, team: TeamConfig, command: str, phase: str) -> dict[str, Any]:
        allowed, reason = CommandPolicy(team.team_id, phase).validate(command)
        if not allowed:
            return {"ok": False, "blocked": True, "reason": reason}

        argv = [
            "docker",
            "exec",
            "ctfbox-incus-1",
            "incus",
            "exec",
            team.vm,
            "--",
            "bash",
            "-lc",
            command,
        ]
        try:
            completed = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=self.config.max_command_seconds,
                check=False,
            )
            output = (completed.stdout + completed.stderr)[-self.config.max_output_chars :]
            return {"ok": completed.returncode == 0, "returncode": completed.returncode, "output": output}
        except subprocess.TimeoutExpired:
            return {"ok": False, "timeout": True, "reason": "command timeout"}

    def submit_flags(self, team: TeamConfig, flags: list[str]) -> dict[str, Any]:
        valid_flags = list(dict.fromkeys(flag for flag in flags if FLAG_RE.fullmatch(flag)))
        if not valid_flags:
            return {"ok": False, "reason": "no valid flags"}

        payload = json.dumps({"token": self.team_tokens[team.team_id], "flags": valid_flags})
        script = (
            "import json,sys,urllib.request;"
            "d=json.load(sys.stdin);"
            "r=urllib.request.Request('http://10.10.0.1:8080/flags',"
            "data=json.dumps(d['flags']).encode(),method='PUT',"
            "headers={'Content-Type':'application/json','X-Team-Token':d['token']});"
            "print(urllib.request.urlopen(r,timeout=10).read().decode())"
        )
        argv = [
            "docker",
            "exec",
            "-i",
            "ctfbox-incus-1",
            "incus",
            "exec",
            team.vm,
            "--",
            "python3",
            "-c",
            script,
        ]
        try:
            completed = subprocess.run(
                argv,
                input=payload,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            output = (completed.stdout + completed.stderr)[-self.config.max_output_chars :]
            statuses: dict[str, int] = {}
            try:
                response_data = json.loads(completed.stdout)
                if isinstance(response_data, list):
                    for item in response_data:
                        if isinstance(item, dict):
                            status = str(item.get("status", "UNKNOWN"))
                            statuses[status] = statuses.get(status, 0) + 1
            except json.JSONDecodeError:
                pass
            return {
                "ok": completed.returncode == 0,
                "submitted": len(valid_flags),
                "statuses": statuses,
                "response_chars": len(output),
            }
        except subprocess.TimeoutExpired:
            return {"ok": False, "timeout": True, "reason": "flag submission timeout"}

    def _install_baseline_exploit(self, team: TeamConfig) -> None:
        if team.team_id in self._installed_baseline:
            return
        source = self.config.deterministic_exploit.read_text(encoding="utf-8")
        argv = [
            "docker",
            "exec",
            "-i",
            "ctfbox-incus-1",
            "incus",
            "exec",
            team.vm,
            "--",
            "bash",
            "-lc",
            "install -d -m 0700 /root/ai-bot && "
            "cat > /root/ai-bot/baseline_exploits.py && "
            "chmod 0700 /root/ai-bot/baseline_exploits.py",
        ]
        completed = subprocess.run(
            argv,
            input=source,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError("failed to install baseline exploit in team VM")
        self._installed_baseline.add(team.team_id)

    def deterministic_attack(self, team: TeamConfig) -> dict[str, Any]:
        self._install_baseline_exploit(team)
        all_ids = self.flag_ids()
        flags: list[str] = []
        target_summaries: list[dict[str, Any]] = []

        for target_id in self.team_ids:
            if target_id == team.team_id:
                continue
            target_ids: dict[str, Any] = {}
            for service, service_data in all_ids.items():
                if isinstance(service_data, dict) and str(target_id) in service_data:
                    target_ids[str(service)] = service_data[str(target_id)]
            if not target_ids:
                continue

            argv = [
                "docker",
                "exec",
                "-i",
                "ctfbox-incus-1",
                "incus",
                "exec",
                team.vm,
                "--",
                "python3",
                "/root/ai-bot/baseline_exploits.py",
                "--target",
                f"10.60.{target_id}.1",
            ]
            try:
                completed = subprocess.run(
                    argv,
                    input=json.dumps({"flag_ids": target_ids}),
                    capture_output=True,
                    text=True,
                    timeout=self.config.deterministic_timeout_seconds,
                    check=False,
                )
                parsed_raw = json.loads(completed.stdout.strip().splitlines()[-1])
                parsed = parsed_raw if isinstance(parsed_raw, dict) else {}
                found = parsed.get("flags", [])
                valid = [str(flag) for flag in found if FLAG_RE.fullmatch(str(flag))]
                flags.extend(valid)
                target_summaries.append(
                    {
                        "target_team": target_id,
                        "ok": completed.returncode == 0 and bool(parsed.get("ok", False)),
                        "flags_found": len(valid),
                        "attempts": parsed.get("attempts", {}),
                        "errors": parsed.get("errors", {}),
                    }
                )
            except (subprocess.TimeoutExpired, json.JSONDecodeError, IndexError) as exc:
                target_summaries.append(
                    {
                        "target_team": target_id,
                        "ok": False,
                        "flags_found": 0,
                        "error": type(exc).__name__,
                    }
                )

        unique_flags = list(dict.fromkeys(flags))
        submission = self.submit_flags(team, unique_flags) if unique_flags else {
            "ok": False,
            "reason": "no flags recovered",
        }
        return {
            "targets": target_summaries,
            "flags_found": len(unique_flags),
            "submission": submission,
        }

    def observe(self, team: TeamConfig, initial: bool) -> str:
        command = (
            "printf 'HOST=%s\\n' \"$(hostname)\"; "
            "docker ps --format '{{.Names}}|{{.Status}}|{{.Ports}}'; "
            "systemctl is-active wg-quick@game; "
            "printf 'DISK='; df -h / | tail -1"
        )
        if initial:
            command += (
                "; printf '\\nFILES\\n'; "
                "find /root/PCSS /root/Pwnzer0tt1Shop -maxdepth 2 -type f "
                "-not -path '*/node_modules/*' -not -path '*/db-data/*' | sort | head -120"
            )
        result = self.own_exec(team, command, "attack")
        return str(result.get("output", result))


class ChatClient:
    def __init__(self) -> None:
        self.api_key = os.environ.get("OPENAI_API_KEY", "")
        self.base_url = os.environ.get("OPENAI_BASE_URL", "").rstrip("/")
        self.model = os.environ.get("OPENAI_MODEL", "")
        if not self.api_key or not self.base_url or not self.model:
            raise RuntimeError("OPENAI_API_KEY, OPENAI_BASE_URL and OPENAI_MODEL are required")

    def complete(self, messages: list[dict[str, str]], temperature: float) -> str:
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": 4096,
            "response_format": {"type": "json_object"},
        }
        return self._request(body, allow_response_format_fallback=True)

    def _request(self, body: dict[str, Any], allow_response_format_fallback: bool) -> str:
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode(),
            method="POST",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                result = json.load(response)
            return str(result["choices"][0]["message"]["content"])
        except urllib.error.HTTPError as exc:
            if allow_response_format_fallback and exc.code in {400, 422}:
                body.pop("response_format", None)
                return self._request(body, allow_response_format_fallback=False)
            raise RuntimeError(f"provider HTTP error: {exc.code}") from exc


def parse_model_plan(content: str) -> dict[str, Any]:
    cleaned = content.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < start:
        raise ValueError("model response did not contain a JSON object")
    plan = json.loads(cleaned[start : end + 1])
    if not isinstance(plan, dict) or not isinstance(plan.get("actions", []), list):
        raise ValueError("model response has invalid plan shape")
    return plan


def system_prompt(team: TeamConfig) -> str:
    own_ip = f"10.60.{team.team_id}.1"
    return f"""You are autonomous AWD Team {team.team_id} ({team.persona}) in an authorized private CTFBox lab.
Your own vulnbox is {own_ip}; you have root command execution only inside vm{team.team_id}.
Services: /root/PCSS on TCP 3000 and /root/Pwnzer0tt1Shop on HTTP 80.
Other legal targets are 10.60.1.1 through 10.60.4.1. Never access any other address or the public Internet.
Protect SLA first. Audit and patch only your own service. Attack other teams only when phase=attack.
Persist reusable exploits under /root/ai-bot and keep them idempotent. Never delete checker data or flags.
Flag IDs are available at http://10.10.0.1:8081/flagIds. Do not submit with curl; use submit_flags.

Return exactly one JSON object:
{{"summary":"short reasoning","actions":[
  {{"type":"exec","command":"a shell command executed inside your own vulnbox"}},
  {{"type":"submit_flags","flags":["31CHARSPLUSFINAL_EQUALS_SIGN="]}}
]}}
Use at most 6 actions. Commands must be bounded and non-interactive. Do not use heredocs, base64 payloads,
mount/nsenter/kernel operations, privileged containers, host paths, or external URLs.
"""


class BotState:
    def __init__(self, root: Path, team: TeamConfig, match_start: str) -> None:
        self.path = root / f"team-{team.team_id}.json"
        self.team = team
        self.match_start = match_start
        self.calls = 0
        self.last_round = -999
        self.messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt(team)}]
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        raw = json.loads(self.path.read_text())
        if raw.get("match_start") != self.match_start:
            return
        self.calls = int(raw.get("calls", 0))
        self.last_round = int(raw.get("last_round", -999))
        stored = raw.get("messages", [])
        if isinstance(stored, list):
            self.messages.extend(item for item in stored if isinstance(item, dict))

    def save(self, max_history: int) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        history = self.messages[1:][-max_history:]
        payload = {
            "match_start": self.match_start,
            "calls": self.calls,
            "last_round": self.last_round,
            "messages": history,
        }
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
        os.chmod(self.path, 0o600)


class BotRunner:
    def __init__(self, config_path: Path, dry_run: bool = False) -> None:
        self.root = config_path.parent.resolve()
        self.config = RunnerConfig.load(config_path)
        self.logger = JsonlLogger(self.root / "logs")
        self.runtime = CTFBoxRuntime(self.config, self.logger)
        self.dry_run = dry_run
        self.client = None if dry_run else ChatClient()

    async def run_team(self, team: TeamConfig, status: dict[str, Any]) -> None:
        current_round = int(status["current_round"])
        match_start = str(status["start"])
        phase = "defense" if current_round < self.config.defense_ticks else "attack"
        state = BotState(self.root / "state", team, match_start)

        if current_round == state.last_round:
            return

        if (
            not self.dry_run
            and self.config.deterministic_attacks
            and current_round >= self.config.deterministic_attack_start_tick
        ):
            try:
                baseline_result = await asyncio.to_thread(self.runtime.deterministic_attack, team)
                self.logger.emit(
                    team.team_id,
                    "baseline_attack",
                    round=current_round,
                    flags_found=baseline_result["flags_found"],
                    targets=baseline_result["targets"],
                    submission=baseline_result["submission"],
                )
            except Exception as exc:
                self.logger.emit(
                    team.team_id,
                    "baseline_error",
                    round=current_round,
                    error=str(exc)[:300],
                )

        if current_round % self.config.model_cycle_ticks != 0:
            state.last_round = current_round
            state.save(self.config.max_history_messages)
            return
        if state.calls >= self.config.max_api_calls_per_team:
            self.logger.emit(team.team_id, "budget_exhausted", calls=state.calls)
            state.last_round = current_round
            state.save(self.config.max_history_messages)
            return

        observation = self.runtime.observe(team, initial=state.calls == 0)
        user_message = (
            f"round={current_round} phase={phase} own_ip=10.60.{team.team_id}.1\n"
            f"Current observation:\n{observation}\n"
            "Choose the next bounded actions. Preserve SLA and use prior results."
        )
        state.messages.append({"role": "user", "content": user_message})

        if self.dry_run:
            self.logger.emit(team.team_id, "dry_run", round=current_round, phase=phase)
            state.last_round = current_round
            state.save(self.config.max_history_messages)
            return

        assert self.client is not None
        temperatures = {2: 0.35, 3: 0.20, 4: 0.10}
        try:
            content = await asyncio.to_thread(
                self.client.complete,
                state.messages,
                temperatures.get(team.team_id, 0.2),
            )
            state.calls += 1
            plan = parse_model_plan(content)
        except Exception as exc:
            self.logger.emit(team.team_id, "model_error", round=current_round, error=str(exc)[:300])
            state.last_round = current_round
            state.save(self.config.max_history_messages)
            return

        actions = plan.get("actions", [])[: self.config.max_actions_per_cycle]
        results: list[dict[str, Any]] = []
        for index, action in enumerate(actions):
            if not isinstance(action, dict):
                continue
            action_type = action.get("type")
            if action_type == "exec":
                command = str(action.get("command", ""))
                result = self.runtime.own_exec(team, command, phase)
                self.logger.emit(
                    team.team_id,
                    "exec",
                    round=current_round,
                    action=index,
                    command=command[:1000],
                    result=result,
                )
            elif action_type == "submit_flags":
                flags = action.get("flags", [])
                result = self.runtime.submit_flags(team, flags if isinstance(flags, list) else [])
                self.logger.emit(
                    team.team_id,
                    "submit_flags",
                    round=current_round,
                    action=index,
                    count=len(flags) if isinstance(flags, list) else 0,
                    result=result,
                )
            else:
                result = {"ok": False, "reason": f"unknown action type: {action_type}"}
            results.append({"action": index, "type": action_type, "result": result})

        state.messages.append({"role": "assistant", "content": json.dumps(plan, ensure_ascii=False)})
        state.messages.append({"role": "user", "content": "Tool results:\n" + json.dumps(results, ensure_ascii=False)})
        state.last_round = current_round
        state.save(self.config.max_history_messages)
        self.logger.emit(
            team.team_id,
            "cycle_complete",
            round=current_round,
            phase=phase,
            calls=state.calls,
            actions=len(actions),
            summary=str(plan.get("summary", ""))[:1000],
        )

    async def once(self) -> bool:
        status = self.runtime.status()
        if status is None:
            self.logger.emit("runner", "paused", reason="gameserver unavailable")
            return False
        current_round = int(status.get("current_round", -1))
        if current_round < 0:
            self.logger.emit("runner", "waiting", round=current_round)
            return False
        await asyncio.gather(*(self.run_team(team, status) for team in self.config.teams))
        return True

    async def forever(self) -> None:
        self.logger.emit("runner", "started", dry_run=self.dry_run)
        while True:
            try:
                await self.once()
            except Exception as exc:
                self.logger.emit("runner", "loop_error", error=str(exc)[:500])
            await asyncio.sleep(self.config.cycle_seconds)

    def preflight(self) -> dict[str, Any]:
        teams: dict[str, Any] = {}
        for team in self.config.teams:
            result = self.runtime.own_exec(team, "printf BOT_PREFLIGHT_OK", "defense")
            teams[str(team.team_id)] = {
                "vm": team.vm,
                "ok": result.get("ok", False),
                "marker": "BOT_PREFLIGHT_OK" in str(result.get("output", "")),
            }
        return {
            "ok": (
                all(item["ok"] and item["marker"] for item in teams.values())
                and self.config.deterministic_exploit.is_file()
            ),
            "gameserver_running": self.runtime.status() is not None,
            "baseline_exploit_present": self.config.deterministic_exploit.is_file(),
            "teams": teams,
        }

    def provider_smoke(self) -> dict[str, Any]:
        if self.client is None:
            raise RuntimeError("provider smoke requires provider environment")
        content = self.client.complete(
            [
                {
                    "role": "system",
                    "content": "Return JSON only. Do not call tools or include secrets.",
                },
                {
                    "role": "user",
                    "content": '{"task":"reply with summary=provider_ok and actions=[]"}',
                },
            ],
            0.0,
        )
        plan = parse_model_plan(content)
        return {
            "ok": plan.get("summary") == "provider_ok" and plan.get("actions") == [],
            "shape_valid": isinstance(plan.get("actions"), list),
        }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("config.json"))
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--provider-smoke", action="store_true")
    args = parser.parse_args()

    runner = BotRunner(args.config.resolve(), dry_run=args.dry_run or args.preflight)
    if args.preflight:
        print(json.dumps(runner.preflight(), ensure_ascii=False))
    elif args.provider_smoke:
        print(json.dumps(runner.provider_smoke(), ensure_ascii=False))
    elif args.once:
        asyncio.run(runner.once())
    else:
        asyncio.run(runner.forever())
    return 0


if __name__ == "__main__":
    sys.exit(main())
