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


def robert_notes_layout(from_original=True):
    """Merge interleaved dual-layer English fragments on RobertNote1/3 and ease line spacing."""
    old_ls = -54.939998626708984
    new_ls = -35.0
    # (path_id, orig_english, previous_translated, merged_chinese, adjust_line_spacing)
    specs = [
        (
            149586,
            "Mr Ald    e: Can     swa        ily,\n ea  ly     ipulat   , \nstay        radar\r",
            "奥尔德……先生：能……容易，\n容易……被操纵，\n保持……低调\r",
            "奥尔德里奇先生：容易被说动，\n 很容易被操纵，\n低调行事\r",
            True,
        ),
        (
            149506,
            "       ridg        be    . yed eas\n    si  man     ed \n     under\r",
            "       阿尔德里奇        能被    . 轻易操纵\n    容易  被操纵     \n     不引人注目\r",
            "",
            False,
        ),
        (
            150602,
            "\n\n   Joanne:       her         this \n       KEEP ",
            "\n\n   乔安妮：       她         这\n       留着 ",
            "\n\n   乔安妮：别让她掺和进来\n       确保她安全",
            True,
        ),
        (
            150565,
            "\n\n             keep      OUT of\n              HER SAFE",
            "\n\n             别      靠近\n              她的安全屋",
            "",
            False,
        ),
        (
            149589,
            "        searc         room          edly\n        ky bas    ,    after         ing\r",
            "        搜寻         房间          次\n        险的混    ，    还在         找\r",
            " 杰森：一再搜我的房间\n  鬼鬼祟祟的混蛋，肯定在找什么\r",
            True,
        ),
        (
            150539,
            " Jason:     hed my         repeat\n  snea       tard, is        someth\r",
            " 杰森：     翻查了我的         好几\n  阴险的混       蛋，还在       找什么\r",
            "",
            False,
        ),
        (
            150232,
            "          stay    her        side\n   has     keys     the     dom \r",
            "          留在    她        身边\n   有     钥匙     那     dom \r",
            " 梅根：尽量和她搞好关系，\n   她掌握着关键资源\r",
            True,
        ),
        (
            149428,
            " Megan:      on      good      , \n       the       to      king \r",
            " 梅根：      好      ……      ， \n       ……       ……      王 \r",
            "",
            False,
        ),
        (
            150202,
            "           Dave:          te     spac  , \n        just       at arms          so  \n         doesn’t          mage\r\n",
            "           戴夫：          te     spac  , \n        just       at arms          so  \n         doesn’t          mage\r\n",
            "           戴夫：彻头彻尾的废物，\n        和他保持距离，免得他\n         闯出什么祸\r\n",
            True,
        ),
        (
            149165,
            "\r                      was   of      e \n             keep         length     he \n                   do da\n",
            "\r                      是   的      他 \n             保持         距离     别 \n                   惹麻\n",
            "",
            False,
        ),
        (
            150434,
            "Th   h  e  w  s to   ap   u.",
            "Th   h  e  w  s to   ap   u.",
            "它们有办法困住你。",
            False,
        ),
        (
            149416,
            "  ey  av     ay      tr    yo",
            "  ey  av     ay      tr    yo",
            "",
            False,
        ),
    ]
    edits = {}
    for pid, orig_text, prev_text, target_text, adjust_ls in specs:
        fields = {"m_text": (orig_text if from_original else prev_text, target_text)}
        if adjust_ls:
            fields["m_lineSpacing"] = (old_ls, new_ls)
        edits[pid] = fields
    for pid in (149484, 150076):
        edits[pid] = {"m_lineSpacing": (old_ls, new_ls)}
    return edits


def merge_changes(*groups):
    merged = {}
    for group in groups:
        for pid, fields in group.items():
            merged.setdefault(pid, {}).update(fields)
    return merged


def patch_scene(source, output, changes, include_defaults=True):
    if include_defaults:
        changes = merge_changes(changes, speaker_layout(), robert_notes_layout(from_original=True))
    if output.exists():
        raise FileExistsError(output)
    env = environment(source)
    if "globalgamemanagers.assets" not in {asset.name for asset in env.files.values()}:
        env.load_file(str(data_dir / "globalgamemanagers.assets"))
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
