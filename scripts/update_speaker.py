"""Upgrade the verified note72 payload without rebuilding text or images."""
import json
import shutil
import UnityPy
from build_patch import PROJECT, sha
from patch_scene import patch_scene, speaker_layout


def main():
    previous = PROJECT / "Build/with-note72"
    output = PROJECT / "Build/speaker-layout"
    manifest = json.loads((previous / "text_build.json").read_text(encoding="utf-8"))
    scene = "Side Alley_Data/level1"
    if manifest["buildid"] != "25168589" or sha(previous / scene) != "1864b3fdfc0f8b5e875b4d123b6c5ff9f9a0d581e8bde466e385876a24853c3e":
        raise ValueError("Unexpected scene version")
    output.mkdir()
    for row in manifest["files"]:
        path = row["path"]
        src, dst = previous / path, output / path
        if not src.resolve().is_relative_to(previous.resolve()) or sha(src) != row["sha256"]:
            raise ValueError(path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if path == scene:
            patch_scene(src.parent, dst, {})
            before, after = [next(iter(UnityPy.load(p.read_bytes()).files.values())).objects for p in (src, dst)]
            if before.keys() != after.keys() or {i for i in before if before[i].get_raw_data() != after[i].get_raw_data()} != set(speaker_layout()):
                raise ValueError("Unexpected scene changes")
            print("Verified", len(before), "objects, only SpeakerName moved")
            row["sha256"] = sha(dst)
        else:
            shutil.copyfile(src, dst)
            if sha(dst) != row["sha256"]:
                raise ValueError(path)
    (output / "text_build.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
