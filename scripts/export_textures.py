import json
from pathlib import Path
import re

import UnityPy

project = Path(__file__).resolve().parents[1]
data = project / "Game" / "Side Alley_Data"
out = project / "Analysis" / "textures"
out.mkdir(parents=True, exist_ok=True)
provenance = {}
excluded = []
for file in sorted(data.glob("*.assets")):
    env = UnityPy.load(str(file))
    sprites = {}
    for obj in env.objects:
        if obj.type.name == "Sprite":
            sprite = obj.read()
            if sprite.m_RD.texture.m_FileID == 0:
                sprites.setdefault(sprite.m_RD.texture.m_PathID, []).append(
                    {"path_id": obj.path_id, "name": sprite.m_Name}
                )
    for obj in env.objects:
        if obj.type.name != "Texture2D":
            continue
        texture = obj.read()
        if not texture.m_Width or not texture.m_Height or re.search(
            r"(^Font Texture$| Atlas$|^Splash Screen Unity Logo$)", texture.m_Name
        ):
            excluded.append([file.name, obj.path_id, texture.m_Name])
            continue
        safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", texture.m_Name)[:95]
        name = f"{file.stem}_{obj.path_id}_{safe_name}.png"
        texture.image.save(out / name)
        provenance[name] = {
            "asset_file": file.name,
            "path_id": obj.path_id,
            "name": texture.m_Name,
            "sprites": sprites.get(obj.path_id, []),
        }
(project / "Analysis" / "texture-provenance.json").write_text(
    json.dumps(provenance, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
print(f"Exported {len(provenance)} textures, skipped {len(excluded)} engine and font textures")
