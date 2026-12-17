"""deploy/remote-deploy.sh backs up the database before it changes anything."""

import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "remote-deploy.sh"


def _run(tmp_path, *, backup_exit=None):
    """Run the script's steps up to the switch of releases, with made-up commands and folders."""
    root, bin_dir, log = tmp_path / "healthsync", tmp_path / "bin", tmp_path / "log"
    bin_dir.mkdir()
    log.touch()
    for name in ("aws", "tar", "rm", "ln"):
        (bin_dir / name).write_text(f'#!/bin/sh\necho {name} >> "{log}"\n')
        (bin_dir / name).chmod(0o755)
    if backup_exit is not None:
        deploy = root / "current" / "deploy"
        deploy.mkdir(parents=True)
        (root / "current" / ".env").touch()
        (deploy / "backup.sh").write_text(f'echo backup >> "{log}"\nexit {backup_exit}\n')
    text = SCRIPT.read_text(encoding="utf-8").replace("ROOT=/opt/healthsync", f'ROOT="{root}"')
    head, switch, _ = text.partition('ln -sfn "$REL" "$ROOT/current"')
    assert switch
    script = tmp_path / "script.sh"
    script.write_text(head + switch + "\n")
    result = subprocess.run(["bash", str(script), "bucket", "abc"], capture_output=True, text=True,
                            env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"})
    return result.returncode, log.read_text().split()


def test_backs_up_before_switching_release(tmp_path):
    code, steps = _run(tmp_path, backup_exit=0)
    assert code == 0 and steps[-2:] == ["backup", "ln"]


def test_failed_backup_stops_the_deploy(tmp_path):
    code, steps = _run(tmp_path, backup_exit=1)
    assert code != 0 and "backup" in steps and "ln" not in steps


def test_first_deploy_has_nothing_to_back_up(tmp_path):
    code, steps = _run(tmp_path)
    assert code == 0 and steps[-1] == "ln" and "backup" not in steps
