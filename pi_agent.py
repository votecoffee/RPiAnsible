#!/usr/bin/env python3
"""SSH entry point for one user's Raspberry Pi deployments."""
import argparse
from contextlib import contextmanager
import fcntl
import io
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile

ROOT = Path.home() / ".local/share/rpiansible"
AGENT = Path.home() / ".local/lib/rpiansible/pi_agent.py"
UNIT = "sensor-station.service"
MAX_ARCHIVE = 32 * 1024 * 1024
MAX_AGENT = 512 * 1024
MAX_EXPANDED = 128 * 1024 * 1024
PROTOCOL = "rpiansible-agent-v1"


def run(*args, check=True):
    return subprocess.run(args, check=check, stdin=subprocess.DEVNULL, timeout=45)


def systemctl(*args, check=True):
    return run("systemctl", "--user", *args, check=check)


def active():
    return systemctl("is-active", "--quiet", UNIT, check=False).returncode == 0


def enabled():
    return systemctl("is-enabled", "--quiet", UNIT, check=False).returncode == 0


@contextmanager
def lock():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (ROOT / "operation.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def read_payload(limit):
    data = sys.stdin.buffer.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError(f"Expected a payload between 1 and {limit} bytes")
    return data


def atomic_write(path, data):
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def link(path, target):
    temp = path.with_name(f".{path.name}-{uuid.uuid4().hex}")
    try:
        temp.symlink_to(target, target_is_directory=True)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def extract(payload, target):
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        members = archive.infolist()
        if len(members) > 3000 or sum(item.file_size for item in members) > MAX_EXPANDED:
            raise ValueError("Archive exceeds extraction limits")
        for item in members:
            name = PurePosixPath(item.filename)
            parts = name.parts
            kind = stat.S_IFMT(item.external_attr >> 16)
            if (not parts or name.is_absolute() or ".." in parts or
                    any(part.startswith(".") for part in parts) or
                    "\\" in item.filename or ":" in item.filename or
                    kind not in (0, stat.S_IFREG, stat.S_IFDIR)):
                raise ValueError(f"Unsupported archive path: {item.filename!r}")
            path = target.joinpath(*parts)
            if item.is_dir():
                path.mkdir(parents=True, exist_ok=True)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as source, path.open("xb") as output:
                shutil.copyfileobj(source, output)
            if path.suffix == ".sh":
                path.chmod(0o755)


def restart():
    if not (ROOT / "current/main.py").is_file():
        raise ValueError("Deploy an application with main.py first")
    systemctl("restart", UNIT)
    time.sleep(3)
    if not active():
        raise RuntimeError("Application did not stay active. Check the service logs.")


def activate(target):
    current = ROOT / "current"
    old = current.readlink() if current.is_symlink() else None
    was_active = active()
    should_start = was_active or enabled()
    link(current, target)
    try:
        if should_start:
            restart()
        if old:
            link(ROOT / "previous", old)
    except Exception:
        if old:
            link(current, old)
        else:
            current.unlink()
        if was_active:
            systemctl("reset-failed", UNIT, check=False)
            restart()
        elif should_start:
            systemctl("stop", UNIT)
        raise
    # Retain the current and previous releases only.
    keep = {current.resolve(), (ROOT / "previous").resolve()}
    for release in (ROOT / "releases").iterdir():
        if release.is_dir() and not release.is_symlink() and release.resolve() not in keep:
            shutil.rmtree(release)
    print(f"Selected {target.name}. " + ("Service restarted." if should_start else
                                         "Service is stopped. Start it when ready."))


def deploy():
    payload = read_payload(MAX_ARCHIVE)
    releases = ROOT / "releases"
    releases.mkdir(exist_ok=True)
    target = Path(tempfile.mkdtemp(prefix="release-", dir=releases))
    try:
        extract(payload, target)
        if not (target / "main.py").is_file():
            raise ValueError("Application must contain main.py at its root")
        for source in target.rglob("*.py"):
            compile(source.read_bytes(), str(source.relative_to(target)), "exec")
        config = target / "config.json"
        persistent = ROOT / "config.json"
        if config.is_file() and not persistent.exists():
            atomic_write(persistent, config.read_bytes())
        activate(target)
    finally:
        if target.exists() and (ROOT / "current").resolve() != target.resolve():
            shutil.rmtree(target)


def update_agent(use_backup=False):
    backup = AGENT.with_suffix(".previous.py")
    data = backup.read_bytes() if use_backup else read_payload(MAX_AGENT)
    compile(data, str(AGENT), "exec")
    with tempfile.TemporaryDirectory(dir=AGENT.parent) as directory:
        candidate = Path(directory) / "pi_agent.py"
        candidate.write_bytes(data)
        result = subprocess.run([sys.executable, "-I", str(candidate), "protocol"],
                                stdin=subprocess.DEVNULL, capture_output=True,
                                timeout=10, check=True)
        if result.stdout.strip() != PROTOCOL.encode():
            raise ValueError("Candidate uses an incompatible agent protocol")
    atomic_write(backup, AGENT.read_bytes())
    atomic_write(AGENT, data)
    print("Pi agent replaced. The next SSH request uses the new version.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=(
        "protocol", "status", "logs", "deploy", "restart", "stop", "enable",
        "disable", "rollback", "update-agent", "rollback-agent"))
    action = parser.parse_args().action
    try:
        if action == "protocol":
            print(PROTOCOL)
        elif action == "status":
            current = ROOT / "current"
            print(f"Release: {current.resolve().name if current.is_symlink() else 'none'}",
                  flush=True)
            systemctl("show", UNIT, "--no-pager", "--property=LoadState,ActiveState,SubState,UnitFileState")
        elif action == "logs":
            run("journalctl", "--user-unit", UNIT, "--no-pager", "-n", "100")
        else:
            with lock():
                if action == "deploy":
                    deploy()
                elif action == "restart":
                    restart()
                    print("Service active.")
                elif action == "stop":
                    systemctl("stop", UNIT)
                    print("Service stopped.")
                elif action == "enable":
                    if not active():
                        raise ValueError("Start and verify the service before enabling it at boot")
                    systemctl("enable", UNIT)
                elif action == "disable":
                    systemctl("disable", UNIT)
                elif action == "rollback":
                    if not (ROOT / "previous").is_symlink():
                        raise ValueError("No previous release is available")
                    activate((ROOT / "previous").readlink())
                else:
                    update_agent(use_backup=action == "rollback-agent")
    except (OSError, RuntimeError, ValueError, SyntaxError, zipfile.BadZipFile,
            subprocess.SubprocessError) as exc:
        print(f"RPiAnsible: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
