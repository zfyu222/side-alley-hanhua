"""Build and verify the Side Alley localization payload for Steam Build 25168589."""
import argparse
import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path

import UnityPy
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image
from UnityPy.enums import TextureFormat

from extract_scene import data_dir as DATA, project as PROJECT
from patch_scene import patch_scene

TOOLS = PROJECT.parents[1] / "Tools"
sys.path[:0] = [str(TOOLS / "localization"), str(TOOLS / "image_text")]
from compose_exports import approved
from workflow_resource_occurrences import ResourceResolver, sha
from core import pixel_hash


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--originals", type=Path, default=DATA)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--image-patch", type=Path, required=True)
    parser.add_argument("--previous-payload", type=Path, help="Reuse the verified text payload for a texture-only update.")
    args = parser.parse_args()
    if args.previous_payload:
        update_images(args.originals, args.out, args.image_patch, args.previous_payload)
        return
    for path, expected in json.loads((PROJECT / "original_text_files.json").read_text(encoding="utf-8")).items():
        if sha(args.originals / path) != expected:
            raise ValueError(f"Unexpected original hash for {path}")
    source = PROJECT / "side-alley_text.csv"
    formal = PROJECT / "side-alley_text_translated.csv"
    validation = PROJECT / "TranslateFiles/reports/final_validation.json"
    _, _, lineage = approved(source, formal, validation)
    mapping = source.with_suffix(".mapping.json")
    resolver = ResourceResolver(source, formal, mapping_path=mapping)
    managed, scene = [], {}
    for key, index in resolver.mapping.items():
        original = resolver.sources[index]
        target = resolver.resolve(key, original)
        if key.startswith("Managed/Assembly-CSharp.dll#"):
            token, offset = key.split("#", 1)[1].split("/")
            managed.append({"Token": token, "Offset": offset, "Source": original, "Translation": target})
        elif key.startswith("level1#"):
            path_id, field = key.split("#", 1)[1].split("/")
            scene.setdefault(int(path_id), {})[field] = (original, target)
        else:
            raise ValueError(f"Unsupported mapping location {key}")
    resolver.finish()
    build(args.originals, args.out, managed, scene, args.image_patch, lineage)


def import_images(originals, output, patch):
    patch = patch.resolve(strict=True)
    manifest = json.loads((patch / "IMAGE_PATCH_MANIFEST.json").read_text(encoding="utf-8"))
    if (manifest.get("mode") != "texture"
            or manifest.get("status") != "ready_for_engine_adapter"
            or manifest.get("visual_review", {}).get("status") != "static_pass"):
        raise ValueError("A statically approved texture manifest is required")
    final_csv = PROJECT / "side-alley_images_text_translated.csv"
    if manifest.get("translation_csv_sha256") != sha(final_csv):
        raise ValueError("Image translation hash does not match the approved payload")
    groups = {}
    allowed = {path.name for path in DATA.glob("*.assets")}
    original_hashes = json.loads((PROJECT / "original_text_files.json").read_text(encoding="utf-8"))
    locations = {}
    for region in manifest["entries"]:
        origins = locations.setdefault(region["image_id"], {})
        for origin in region["sources"]:
            location = origin["provenance"]
            key = (location["asset_file"], location["path_id"])
            if origins.setdefault(key, location) != location:
                raise ValueError(f"Conflicting provenance for {key}")
    for entry in manifest["files"]:
        path = (patch / entry["path"]).resolve(strict=True)
        if not path.is_relative_to(patch) or sha(path) != entry["sha256"]:
            raise ValueError("Invalid or changed verified PNG")
        for (asset_name, path_id), location in locations[entry["image_id"]].items():
            if asset_name not in allowed:
                raise ValueError(f"Unsupported image asset file: {asset_name}")
            group = groups.setdefault(asset_name, {})
            if path_id in group:
                raise ValueError(f"Duplicate Texture2D location {asset_name}#{path_id}")
            group[path_id] = (path, entry["image_id"], location["name"])

    for name, edits in groups.items():
        source = originals / name
        if sha(source) != original_hashes.get(name):
            raise ValueError(f"Unexpected original texture asset hash for {name}")
        stream = DATA / f"{name}.resS"
        env = UnityPy.load(*(str(path) for path in (source, stream) if path.is_file()))
        asset = next(file for file in env.files.values() if file.name == name)
        output_images = {}
        for path_id, (path, source_id, name_expected) in edits.items():
            obj = asset.objects[path_id]
            if obj.type.name != "Texture2D":
                raise ValueError(f"Unexpected asset type at {name}#{path_id}")
            texture = obj.read()
            original_image = texture.image.convert("RGBA")
            if texture.m_Name != name_expected or pixel_hash(original_image) != source_id:
                raise ValueError(f"Changed source texture at {name}#{path_id}")
            with Image.open(path) as png:
                target = png.convert("RGBA")
            if target.size != original_image.size:
                raise ValueError(f"Changed dimensions at {name}#{path_id}")
            texture.set_image(target, TextureFormat.RGBA32, mipmap_count=texture.m_MipCount or 1)
            texture.save()
            output_images[path_id] = target.tobytes()
        output_path = output / name
        output_path.write_bytes(asset.save())
        check = next(iter(UnityPy.load(str(output_path)).files.values()))
        if check.objects.keys() != asset.objects.keys():
            raise ValueError(f"Texture asset object inventory changed for {name}")
        for path_id in asset.objects.keys() - output_images.keys():
            if check.objects[path_id].get_raw_data() != asset.objects[path_id].get_raw_data():
                raise ValueError(f"Unrelated asset data changed at {name}#{path_id}")
        for path_id, expected in output_images.items():
            if check.objects[path_id].read().image.convert("RGBA").tobytes() != expected:
                raise ValueError(f"Written texture differs at {name}#{path_id}")
    return {
        "texture_objects": sum(map(len, groups.values())),
        "unique_images": len(manifest["files"]),
        "regions": len(manifest["entries"]),
        "manifest_sha256": sha(patch / "IMAGE_PATCH_MANIFEST.json"),
    }


def update_images(originals, output, image_patch, previous):
    manifest = json.loads((previous / "text_build.json").read_text(encoding="utf-8"))
    _, _, lineage = approved(PROJECT / "side-alley_text.csv",
                             PROJECT / "side-alley_text_translated.csv",
                             PROJECT / "TranslateFiles/reports/final_validation.json")
    if manifest["buildid"] != "25168589" or manifest["lineage"] != lineage:
        raise ValueError("Previous payload does not match the current formally approved text")
    output.mkdir(parents=True, exist_ok=False)
    assets = output / "Side Alley_Data"
    assets.mkdir()
    images = import_images(originals, assets, image_patch)
    for row in manifest["files"]:
        path = Path(row["path"])
        if path.is_absolute() or ".." in path.parts or path.parts[0] != assets.name:
            raise ValueError(f"Invalid previous payload path {path}")
        old = previous / path
        if sha(old) != row["sha256"]:
            raise ValueError(f"Previous payload changed at {path}")
        replacement = output / path
        if path.suffix == ".assets":
            if not replacement.is_file():
                raise ValueError(f"Image update omits existing texture asset file {path}")
            row["sha256"] = sha(replacement)
        else:
            replacement.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(old, replacement)
            if sha(replacement) != row["sha256"]:
                raise ValueError(f"Text payload copy verification failed at {path}")
    if {p.relative_to(output).as_posix() for p in assets.rglob("*") if p.is_file()} != {
        row["path"] for row in manifest["files"]
    }:
        raise ValueError("Texture-only update changed the payload inventory")
    manifest.update(textures=images["texture_objects"], image_payload=images)
    (output / "text_build.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def build_chinese_font(source_ttf, target_ttf, translated_csv=None, weight=400):
    """Instantiate a static Regular TTF from the variable Noto Sans SC font.

    Unity's TMP_FontAsset.CreateFontAsset renders variable fonts at their default
    axis value (wght=100 Thin for NotoSansSC-variable.ttf), making strokes ultra-thin
    and easily erased by negative _FaceDilate materials.
    """
    font = TTFont(str(source_ttf))
    if "fvar" in font:
        instantiateVariableFont(font, {"wght": weight}, inplace=True)
    font.save(str(target_ttf))
    check = TTFont(str(target_ttf))
    if "fvar" in check or "gvar" in check:
        raise ValueError("Static font instantiation left variable font tables intact")
    if check["OS/2"].usWeightClass != weight:
        raise ValueError(f"Unexpected instantiated font weight: {check['OS/2'].usWeightClass}")
    if translated_csv is not None:
        cmap = check.getBestCmap()
        missing = set()
        with Path(translated_csv).open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.reader(handle):
                if not row:
                    continue
                for ch in row[0]:
                    if ord(ch) >= 0x20 and ord(ch) not in cmap:
                        missing.add(ch)
        if missing:
            raise ValueError(f"Instantiated font misses translated characters: {sorted(missing)[:10]}")


def build(originals, output, managed, scene, image_patch=None, lineage=None):
    output.mkdir(parents=True, exist_ok=False)
    support = PROJECT / "scripts/FontSupport/bin/Release/netstandard2.1/SideAlleyChinese.dll"
    assets = output / "Side Alley_Data"
    binary = assets / "Managed"
    binary.mkdir(parents=True)
    subprocess.run(["dotnet", "build", str(PROJECT / "scripts/FontSupport"), "-c", "Release"], check=True)
    edits = output / "managed_edits.json"
    edits.write_text(json.dumps(managed,
                                ensure_ascii=False), encoding="utf-8")
    subprocess.run([
        "dotnet", "run", "--project", str(PROJECT / "scripts/ManagedText"), "-c", "Release", "--",
        "patch", str((originals / "Managed/Assembly-CSharp.dll").resolve()),
        str(edits.resolve()), str((binary / "Assembly-CSharp.dll").resolve()), str(support),
    ], check=True)
    patch_scene(originals, assets / "level1", scene)
    images = import_images(originals, assets, image_patch) if image_patch else None
    shutil.copyfile(support, binary / support.name)
    font = PROJECT.parents[1] / "Tools/Fonts/NotoSC/NotoSansSC-variable.ttf"
    build_chinese_font(font, assets / "SideAlleyChinese.ttf", PROJECT / "side-alley_text_translated.csv")
    payload = []
    for path in sorted(assets.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(assets)
        original = originals / relative
        payload.append({"path": path.relative_to(output).as_posix(), "sha256": sha(path),
                        "original_sha256": sha(original) if original.is_file() else None})
    manifest = {"buildid": "25168589", "managed": len(managed), "scene": sum(map(len, scene.values())),
                "textures": images["texture_objects"] if images else 0,
                "image_payload": images, "lineage": lineage, "files": payload}
    (output / "text_build.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
