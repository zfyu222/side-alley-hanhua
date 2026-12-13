import json
from pathlib import Path

import UnityPy
from UnityPy.helpers.TypeTreeHelper import write_typetree
from UnityPy.streams import EndianBinaryWriter

from extract_scene import data_dir, environment, project


def serialize(obj, node, values):
    writer = EndianBinaryWriter(endian=obj.reader.endian)
    write_typetree(values, node, writer, obj.assets_file)
    return writer.bytes


def speaker_layout():
    # Move the shared 60 pt TMP name above the arrow line in canvas units.
    old = {"x": 152.39999389648438, "y": -58.20000076293945}
    return {108725: {"m_AnchoredPosition": (old, dict(old, y=-18.200000762939453))}}


def patch_scene(source, output, changes):
    changes = {**changes, **speaker_layout()}
    if output.exists():
        raise FileExistsError(output)
    env = environment(source)
    level = next(asset for asset in env.files.values() if asset.name == "level1")
    edits = {}
    for path_id, fields in changes.items():
        obj = level.objects[path_id]
        node = obj._get_typetree_node()
        values = obj.read_typetree(node)
        if values is None:
            raise ValueError(f"Missing scene tree: {path_id}")
        if serialize(obj, node, values) != obj.get_raw_data():
            raise ValueError(f"Scene tree is not lossless: {path_id}")
        for field, (original, translation) in fields.items():
            if values.get(field) != original:
                raise ValueError(f"Unexpected original level1#{path_id}/{field}")
            values[field] = translation
        edits[path_id] = serialize(obj, node, values)

    for path_id, data in edits.items():
        level.objects[path_id].set_raw_data(data)
    temporary = output.with_suffix(".tmp")
    try:
        temporary.write_bytes(level.save())
        managers = source / "globalgamemanagers.assets"
        check = UnityPy.load(str(managers if managers.exists() else data_dir / managers.name))
        check.typetree_generator = env.typetree_generator
        patched = check.load_file(temporary.read_bytes(), name="level1")
        if patched.objects.keys() != level.objects.keys():
            raise ValueError("Scene object inventory changed")
        for path_id, expected in edits.items():
            obj = patched.objects[path_id]
            if obj.get_raw_data() != expected:
                raise ValueError(f"Scene payload changed after saving: {path_id}")
            actual = obj.read_typetree()
            for field, (_, translation) in changes[path_id].items():
                if actual[field] != translation:
                    raise ValueError(f"Scene text re-read failed: {path_id}/{field}")
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    smoke = project / "Analysis"
    changes = {}
    for row in json.loads((smoke / "scene-text.json").read_text(encoding="utf-8")):
        path_id, field = row["resource"].split("#", 1)[1].split("/")
        changes.setdefault(int(path_id), {})[field] = (row["source"], "仅用于隔离验证的中文")
    patch_scene(data_dir, smoke / "level1.smoke", changes)
    print(f"Verified {sum(map(len, changes.values()))} scene fields")
