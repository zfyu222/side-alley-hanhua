"""Upgrade the verified font-visibility payload by merging interleaved RobertNote1/3 layers."""
import json
import shutil
import UnityPy

from build_patch import PROJECT, sha
from patch_scene import patch_scene, robert_notes_layout


def main():
    previous = PROJECT / "Build/font-visibility"
    output = PROJECT / "Build/robert-notes"
    manifest = json.loads((previous / "text_build.json").read_text(encoding="utf-8"))
    scene = "Side Alley_Data/level1"
    if manifest["buildid"] != "25168589":
        raise ValueError("Unexpected buildid")

    edits = robert_notes_layout(from_original=False)
    output.mkdir(parents=True, exist_ok=False)

    for row in manifest["files"]:
        path = row["path"]
        src, dst = previous / path, output / path
        if not src.resolve().is_relative_to(previous.resolve()) or sha(src) != row["sha256"]:
            raise ValueError(f"Unexpected previous file hash: {path}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        if path == scene:
            patch_scene(src.parent, dst, edits, include_defaults=False)
            before, after = [next(iter(UnityPy.load(p.read_bytes()).files.values())).objects for p in (src, dst)]
            changed = {i for i in before if before[i].get_raw_data() != after[i].get_raw_data()}
            if before.keys() != after.keys() or changed != set(edits):
                raise ValueError(f"Unexpected scene changes: {changed ^ set(edits)}")
            print(f"Verified {len(before)} scene objects, exactly {len(changed)} RobertNote objects updated")
            row["sha256"] = sha(dst)
        else:
            shutil.copyfile(src, dst)
            if sha(dst) != row["sha256"]:
                raise ValueError(f"Copy verification failed: {path}")

    (output / "text_build.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Built and verified {output} ({len(manifest['files'])} targets)")


if __name__ == "__main__":
    main()
