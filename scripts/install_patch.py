"""Install the verified Side Alley payload with backups, or restore the original."""
import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile

from build_patch import PROJECT, sha


def json_file(path):
    return json.loads(path.read_text(encoding="utf-8"))


def game_running():
    listing = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq Side Alley.exe", "/FO", "CSV", "/NH"],
        check=True, capture_output=True, text=True, errors="replace",
    )
    return '"side alley.exe"' in listing.stdout.lower()


def replace_file(source, target):
    with NamedTemporaryFile(prefix=".side-alley-", suffix=".tmp", dir=target.parent, delete=False) as handle:
        stage = Path(handle.name)
    try:
        shutil.copyfile(source, stage)
        os.replace(stage, target)
    finally:
        stage.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payload", type=Path, required=True)
    parser.add_argument("--previous-payload", type=Path, help="Previously installed build to upgrade from.")
    parser.add_argument("--restore", action="store_true")
    args = parser.parse_args()
    game = (PROJECT / "Game").resolve(strict=True)
    payload = args.payload.resolve(strict=True)
    manifest = json_file(payload / "text_build.json")
    backup = PROJECT / "Backup/original-build-25168589"
    allowlist = {
        "Side Alley_Data/level1",
        "Side Alley_Data/Managed/Assembly-CSharp.dll",
        "Side Alley_Data/Managed/SideAlleyChinese.dll", "Side Alley_Data/SideAlleyChinese.ttf",
    }
    asset_paths = {f"Side Alley_Data/{name}" for name in (
        "globalgamemanagers.assets", "resources.assets", "sharedassets0.assets", "sharedassets1.assets",
    )}
    rows = manifest["files"]
    paths = {row["path"] for row in rows}
    if (manifest.get("buildid") != "25168589" or not manifest.get("lineage")
            or len(rows) != len(paths) or not allowlist <= paths <= (allowlist | asset_paths)):
        raise ValueError("Unexpected install payload")
    if game_running():
        raise RuntimeError("Exit Side Alley before installing or restoring files.")
    previous_root = args.previous_payload.resolve(strict=True) if args.previous_payload else None
    previous = {}
    if previous_root:
        earlier = json_file(previous_root / "text_build.json")
        if earlier["buildid"] != manifest["buildid"]:
            raise ValueError("The previous payload targets a different Steam build")
        previous = {row["path"]: row for row in earlier["files"]}
    pending = []
    for row in rows:
        relative = PurePosixPath(row["path"])
        target = game / relative
        if not target.resolve().is_relative_to(game):
            raise ValueError(f"Target escapes game directory: {relative}")
        new = payload / relative
        original = row.get("original_sha256")
        current = sha(target) if target.is_file() else None
        rollback_source = new
        known = {original, row["sha256"]}
        if row["path"] in previous:
            before = previous[row["path"]]
            if before.get("original_sha256") != original:
                raise ValueError(f"Previous payload baseline differs: {relative}")
            if current == before["sha256"]:
                rollback_source = previous_root / relative
                if sha(rollback_source) != current:
                    raise ValueError(f"Previous payload changed: {relative}")
                known.add(current)
        if sha(new) != row["sha256"] or current not in known:
            raise ValueError(f"Unrecognized file or modified payload: {relative}")
        saved = backup / relative
        if original is not None:
            if not saved.exists() and current == original and not args.restore:
                saved.parent.mkdir(parents=True, exist_ok=True)
                replace_file(target, saved)
            if (current != original or saved.exists()) and sha(saved) != original:
                raise ValueError(f"Original backup missing or changed: {relative}")
        desired = original if args.restore else row["sha256"]
        if current != desired:
            pending.append((target, saved if args.restore else new, current, desired,
                            saved if current == original else rollback_source))
    applied = []
    try:
        if game_running():
            raise RuntimeError("Exit Side Alley before installing or restoring files.")
        for target, source, current, desired, rollback_source in pending:
            if desired is None:
                target.unlink()
            else:
                replace_file(source, target)
            applied.append((target, current, rollback_source))
            if (sha(target) if target.is_file() else None) != desired:
                raise ValueError(f"Deployment verification failed: {target}")
    except BaseException:
        for target, previous, source in reversed(applied):
            if previous is None:
                target.unlink(missing_ok=True)
            else:
                replace_file(source, target)
        raise
    print(f"{'Restored' if args.restore else 'Installed'} {len(pending)} files. Verified {len(rows)} targets.")


if __name__ == "__main__":
    main()
