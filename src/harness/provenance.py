"""Best-effort provenance without optional system dependencies."""

import ctypes
import os
import platform
import subprocess
from pathlib import Path
from typing import Any

import httpx

from harness.config import Model, read_text


def total_memory() -> int | None:
    try:
        if platform.system() == "Windows":

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (name, ctypes.c_ulonglong)
                    for name in (
                        "total",
                        "avail",
                        "page",
                        "avail_page",
                        "virt",
                        "avail_virt",
                        "ext",
                    )
                ]

            status = MemoryStatus()
            status.length = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.total)
        elif platform.system() == "Linux":
            for line in read_text(Path("/proc/meminfo")).splitlines():
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) * 1024
        elif platform.system() == "Darwin":
            return int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], timeout=5))
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return None
    return None


def git_state(root: Path = Path(".")) -> tuple[str, bool]:
    commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=root, encoding="utf-8", timeout=5
    ).strip()
    dirty = bool(
        subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=root, encoding="utf-8", timeout=5
        ).strip()
    )
    return commit, dirty


def collect_provenance(allow_dirty: bool, root: Path = Path(".")) -> dict[str, Any]:
    commit, dirty = git_state(root)
    if dirty and not allow_dirty:
        raise ValueError("working tree is dirty; use --allow-dirty to record this explicitly")
    return {
        "git_commit": commit,
        "cpu": platform.processor() or None,
        "cores": os.cpu_count(),
        "total_ram_bytes": total_memory(),
        "os": platform.platform(),
        "environment": {"dirty": dirty, "allow_dirty": allow_dirty},
    }


def runtime_metadata(model: Model, timeout_s: float) -> dict[str, Any]:
    result: dict[str, Any] = {
        "config": model.model_dump(mode="json"),
        "unverified": [
            "file_sha256",
            "quant",
            "runtime",
            "runtime_version",
            "num_ctx",
            "prompt_cache",
        ],
        "sampling_unverified": not model.send_extras,
        "raw": None,
    }
    if model.backend == "synthetic":
        result["synthetic"] = True
        return result
    try:
        headers = {}
        if model.api_key_env and os.environ.get(model.api_key_env):
            headers["Authorization"] = f"Bearer {os.environ[model.api_key_env]}"
        response = httpx.get(
            model.endpoint.rstrip("/") + "/models", timeout=timeout_s, headers=headers
        )
        response.raise_for_status()
        secret = os.environ.get(model.api_key_env) if model.api_key_env else None
        if secret and secret in response.text:
            result["metadata_unavailable"] = True
        else:
            result["raw"] = response.json()
    except (httpx.HTTPError, ValueError):
        result["metadata_unavailable"] = True
    return result
