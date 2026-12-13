"""Antigravity eklenti kanca calistiricisi: .env koruma ve ruff/pytest zorunlu dogrulama."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

CODE_EXTENSIONS = {".py", ".sql", ".toml", ".yaml", ".yml"}
ENV_FILE_RE = re.compile(r"^\.env(\..+)?$")


def _workspace_root(payload: dict) -> Path:
    candidates = [payload.get("cwd"), *(payload.get("workspacePaths") or [])]
    for raw in candidates:
        if raw:
            path = Path(raw).resolve()
            if (path / ".venv").exists() or (path / "pyproject.toml").exists():
                return path
    for parent in Path(__file__).resolve().parents:
        if (parent / "pyproject.toml").exists():
            return parent
    return Path.cwd().resolve()


def _run_checks(root: Path, include_pytest: bool = True) -> tuple[bool, str]:
    ruff_bin = root / ".venv" / "bin" / "ruff"
    pytest_bin = root / ".venv" / "bin" / "pytest"
    if os.name == "nt":
        ruff_bin = root / ".venv" / "Scripts" / "ruff.exe"
        pytest_bin = root / ".venv" / "Scripts" / "pytest.exe"

    commands = [("ruff", [str(ruff_bin), "check", "."])]
    if include_pytest:
        commands.append(("pytest", [str(pytest_bin), "-q"]))
    failures: list[str] = []
    for label, cmd in commands:
        if not Path(cmd[0]).exists():
            failures.append(f"[{label}] ikili bulunamadı: {cmd[0]}")
            continue
        proc = subprocess.run(
            cmd,
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode != 0:
            output = (proc.stdout + "\n" + proc.stderr).strip()
            if len(output) > 2000:
                output = "...(kısaltıldı)...\n" + output[-2000:]
            failures.append(f"[{label} çıkış={proc.returncode}]\n{output}")
    return (not failures), "\n\n".join(failures)


def _handle_pre_read(payload: dict) -> dict:
    args = (payload.get("toolCall") or {}).get("args") or {}
    raw_path = str(args.get("Path") or args.get("path") or "").strip()
    if not raw_path:
        return {"decision": "allow"}
    target = Path(raw_path)
    name = target.name
    if ENV_FILE_RE.match(name) and name != ".env.example":
        return {
            "decision": "deny",
            "reason": ".claude/settings.json ve GEMINI.md gereği .env dosyaları okunamaz.",
        }
    return {"decision": "allow"}


def _is_workspace_code_file(root: Path, raw_path: str) -> bool:
    if not raw_path:
        return False
    try:
        target = Path(raw_path).resolve()
        target.relative_to(root)
    except ValueError:
        return False
    return target.suffix.lower() in CODE_EXTENSIONS


def _handle_post_edit(payload: dict) -> dict:
    root = _workspace_root(payload)
    args = (payload.get("toolCall") or {}).get("args") or {}
    raw_path = str(args.get("Path") or args.get("path") or "").strip()
    if not _is_workspace_code_file(root, raw_path):
        return {}
    ok, details = _run_checks(root, include_pytest=False)
    if ok:
        return {}
    return {
        "overwriteResult": (
            "Dosya güncellendi ANCAK zorunlu lint doğrulaması (.venv/bin/ruff check .) "
            "başarısız oldu. Lütfen hataları düzeltin:\n\n" + details
        )
    }


def _handle_stop(payload: dict) -> dict:
    reason = payload.get("terminationReason") or "NO_TOOL_CALL"
    if reason != "NO_TOOL_CALL":
        return {}
    exec_num = int(payload.get("executionNum") or 0)
    if payload.get("continuationActive") and exec_num >= 3:
        return {}
    root = _workspace_root(payload)
    ok, details = _run_checks(root, include_pytest=True)
    if ok:
        return {}
    return {
        "decision": "continue",
        "reason": (
            "Oturum kapanışı doğrulaması başarısız (.venv/bin/ruff check . / .venv/bin/pytest). "
            "Lütfen aşağıdaki hataları düzeltip doğrulamayı yeniden geçirin:\n\n" + details
        ),
    }


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        raw = sys.stdin.read().strip()
        payload = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        payload = {}

    handlers = {
        "pre_read": _handle_pre_read,
        "post_edit": _handle_post_edit,
        "stop": _handle_stop,
    }
    handler = handlers.get(mode)
    result = handler(payload) if handler else {}
    sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
