"""Sandboxed ``cmd`` tasks: only in the sandbox container, never on the host.

Rules (v3 Background tasks): no network except an allow-list, no secrets, CPU / memory / time caps, operator
tier + HITL (enforced by the policy layer before we get here; ``bg_spawn(kind="cmd")`` always interrupts).
The container mounts ``/data/tables`` read-only and ``/data/tasks/<id>`` read-write.

``SANDBOX_MODE``: ``docker`` (default in compose ``full``) runs ``docker run`` with the caps;
``disabled`` refuses every command. There is deliberately no "local" mode.

Network allow-list. Docker cannot filter egress per host, so:

* **default: none** — ``docker run --network none``; nothing leaves the container.
* **allow-list** — a task may ask for hosts (``args.network = ["api.example.com"]``). Every host must be in the
  admin allow-list ``SANDBOX_NET_ALLOW`` (comma-separated; empty = no host is ever allowed) **and** the operator
  must have set ``SANDBOX_EGRESS_NETWORK``: a docker network created with ``--internal`` (no route out) whose only
  egress is a filtering forward proxy (``SANDBOX_EGRESS_PROXY``, e.g. tinyproxy/squid with ``sandbox/egress-
  allowlist.txt`` as its filter). The container joins that network with ``HTTP(S)_PROXY`` set. The proxy enforces
  the admin list; the per-task list is a subset check so a task can never ask for more. Without the egress
  network configured, any request for network is refused.
"""

from __future__ import annotations

import asyncio
import os
import shlex
from dataclasses import dataclass
from pathlib import Path

SANDBOX_IMAGE = os.getenv("SANDBOX_IMAGE", "fundthesia-sandbox:local")
ALLOWED_BINARIES = ("python", "duckdb", "sqlite3")
MAX_CPUS, MAX_MEMORY_MB = 2.0, 4096


class SandboxError(RuntimeError):
    pass


@dataclass
class SandboxResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False


def net_allow_list() -> set[str]:
    return {h.strip().lower() for h in os.getenv("SANDBOX_NET_ALLOW", "").split(",") if h.strip()}


def network_mode(hosts: list[str] | None) -> tuple[str, list[str]]:
    """(docker --network value, extra env args) for the requested hosts; refuses anything off the allow-list."""
    if not hosts:
        return "none", []
    asked = {h.strip().lower() for h in hosts if h.strip()}
    off = sorted(asked - net_allow_list())
    if off:
        raise SandboxError(f"hosts not on the sandbox allow-list: {', '.join(off)}")
    egress = os.getenv("SANDBOX_EGRESS_NETWORK")
    if not egress:
        raise SandboxError("network allow-list egress is not configured (SANDBOX_EGRESS_NETWORK); cmd runs offline")
    proxy = os.getenv("SANDBOX_EGRESS_PROXY", "http://sandbox-egress:3128")
    env = []
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        env += ["-e", f"{k}={proxy}"]
    env += ["-e", f"SANDBOX_ALLOWED_HOSTS={','.join(sorted(asked))}"]
    return egress, env


def validate_argv(argv: list[str] | str) -> list[str]:
    args = shlex.split(argv) if isinstance(argv, str) else list(argv)
    if not args or Path(args[0]).name not in ALLOWED_BINARIES:
        raise SandboxError(f"only {', '.join(ALLOWED_BINARIES)} may run in the sandbox")
    return args


def build_command(task_id: str, argv: list[str], *, data_root: Path, cpus: float | None = 1.0,
                  memory_mb: int | None = 1024, network: list[str] | None = None, tables_root: Path | None = None,
                  output_dir: Path | None = None) -> list[str]:
    argv = validate_argv(argv)
    net, env = network_mode(network)
    cpus = min(float(cpus or 1.0), MAX_CPUS)
    memory_mb = min(int(memory_mb or 1024), MAX_MEMORY_MB)
    out = output_dir or data_root / "tasks" / task_id
    if data_root.resolve() not in out.resolve().parents:
        raise SandboxError("output directory must belong to the task data volume")
    for parent in (out, *out.parents):
        if parent == data_root:
            break
        if parent.is_symlink():
            raise SandboxError("task output directory cannot contain symlinks")
    return [
        "docker", "run", "--rm", "--name", f"frontier-bg-{task_id}", "--network", net, "--cpus", str(cpus), "--memory", f"{memory_mb}m",
        "--pids-limit", "256", "--read-only", "--tmpfs", "/tmp:rw,size=256m", "--security-opt", "no-new-privileges",
        "--cap-drop", "ALL", "--env-file", "/dev/null", *env, "-v", f"{tables_root or out / 'inputs'}:/data/tables:ro",
        "-v", f"{out}:/out:rw", "-w", "/out", SANDBOX_IMAGE, *argv,
    ]


async def run(task_id: str, argv: list[str] | str, *, timeout_s: int = 600, data_root: Path | None = None,
              network: list[str] | None = None, cpus: float | None = None, memory_mb: int | None = None,
              tables_root: Path | None = None, output_dir: Path | None = None
              ) -> SandboxResult:
    mode = os.getenv("SANDBOX_MODE", "docker")
    if mode != "docker":
        raise SandboxError("sandbox disabled (SANDBOX_MODE != docker)")
    data_root = data_root or Path(os.getenv("DATA_ROOT", "/data"))
    output_dir = output_dir or data_root / "tasks" / task_id
    output_dir.mkdir(parents=True, exist_ok=True)
    if tables_root is None:
        tables_root = output_dir / "inputs"
        tables_root.mkdir(parents=True, exist_ok=True)
    cmd = build_command(task_id, validate_argv(argv), data_root=data_root, cpus=cpus, memory_mb=memory_mb,
                        network=network, tables_root=tables_root, output_dir=output_dir)
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                                                env={"PATH": os.environ.get("PATH", "")})
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
    except (TimeoutError, asyncio.CancelledError) as exc:
        # Killing the docker client alone leaves its container running. Remove the named container as well.
        if proc.returncode is None:
            proc.kill()
        await proc.communicate()
        cleanup = await asyncio.create_subprocess_exec(
            "docker", "rm", "--force", f"frontier-bg-{task_id}", stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL, env={"PATH": os.environ.get("PATH", "")})
        await cleanup.communicate()
        if isinstance(exc, asyncio.CancelledError):
            raise
        return SandboxResult(exit_code=-9, stdout="", stderr="timed out", timed_out=True)
    return SandboxResult(exit_code=proc.returncode or 0, stdout=out.decode()[-20000:], stderr=err.decode()[-5000:])
