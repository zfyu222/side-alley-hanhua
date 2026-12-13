from collections import Counter
from functools import lru_cache
import json
from pathlib import Path

import UnityPy
from UnityPy.helpers.TypeTreeGenerator import TypeTreeGenerator

project = Path(__file__).resolve().parents[1]
data_dir = project / "Game" / "Side Alley_Data"
def environment(data):
    files = [p for p in sorted(data.iterdir()) if p.suffix == ".assets" or p.name in ("level0", "level1")]
    env = UnityPy.load(*map(str, files))
    generator = TypeTreeGenerator("6000.2.9f1")
    generator.load_local_dll_folder(str(data_dir / "Managed"))
    env.typetree_generator = generator
    return env


def main():
    env = environment(data_dir)
    asset_files = {file.name: file for file in env.files.values()}
    texts = []
    stats = Counter()
    fields = {
        "TMPro.TextMeshProUGUI": ("m_text",),
        "TMPro.TextMeshPro": ("m_text",),
        "UnityEngine.UI.Text": ("m_Text",),
        "ChapterTitle": ("dateTextStr", "dayNumberTextStr"),
        "ClientSessionTitle": ("dateTextStr", "weekdayTextStr", "clientNameTextStr", "sessionNumberTextStr"),
        "GeneralTitle": ("dateTextStr", "weekdayTextStr", "clientNameTextStr", "sessionNumberTextStr"),
    }
    @lru_cache(maxsize=None)
    def hierarchy(file, path_id):
        obj = asset_files[file].objects[path_id].read()
        for component in obj.m_Component:
            pointer = component.component
            if pointer.deref().type.name not in ("Transform", "RectTransform"):
                continue
            transform = pointer.read()
            if transform.m_Father:
                parent = transform.m_Father.read().m_GameObject
                ancestor = hierarchy(file, parent.m_PathID)
                return f"{ancestor}/{obj.m_Name}"
        return obj.m_Name


    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        header = obj.parse_monobehaviour_head()
        script = header.m_Script
        if not script:
            continue
        component = script.read()
        name = ".".join(filter(None, [component.m_Namespace, component.m_ClassName]))
        stats[name] += 1
        if name not in fields:
            continue
        tree = obj.read_typetree()
        game_object = hierarchy(obj.assets_file.name, header.m_GameObject.m_PathID) if header.m_GameObject else ""
        for field in fields[name]:
            text = tree[field]
            if text.strip():
                texts.append({
                    "resource": f"{obj.assets_file.name}#{obj.path_id}/{field}",
                    "source": text,
                    "group": name,
                    "scene": game_object,
                })
    (project / "Analysis" / "scene-text.json").write_text(
        json.dumps(texts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Found {len(texts)} nonempty scene fields")
    print(stats.most_common(25))



if __name__ == "__main__":
    main()
