"""Upgrade the verified speaker-layout payload with static Regular font and TMP material/line-spacing fixes."""
import json
import shutil
import subprocess
from pathlib import Path

from build_patch import PROJECT, build_chinese_font, sha


def verify_dll_bindings(support_dll: Path, tmp_dll: Path):
    """Ensure SideAlleyChinese.dll entry points and Unity.TextMeshPro reflection targets exist."""
    dnspy = PROJECT.parents[1] / "Tools/dnSpy-net-win64/bin/dnSpy.Console.exe"
    support_src = subprocess.check_output(
        [str(dnspy), "-t", "SideAlleyChinese.FontSupport", str(support_dll), "--no-color"],
        text=True, errors="replace",
    )
    for required in (
        "public static void Install()",
        "public static string[] Split(",
        "public static string Join(",
        "SanitizeFallbackMaterials",
        "AdjustLineSpacing",
    ):
        if required not in support_src:
            raise ValueError(f"Missing expected member in SideAlleyChinese.dll: {required}")

    tmp_src = subprocess.check_output(
        [str(dnspy), "-t", "TMPro.TMP_MaterialManager", str(tmp_dll), "--no-color"],
        text=True, errors="replace",
    )
    for field_sig in (
        "m_fallbackMaterials",
        "m_materialList",
        "class FallbackMaterial",
        "public Material fallbackMaterial;",
        "class MaskingMaterial",
        "public Material stencilMaterial;",
    ):
        if field_sig not in tmp_src:
            raise ValueError(f"Reflection target missing in Unity.TextMeshPro.dll: {field_sig}")


def main():
    previous = PROJECT / "Build/speaker-layout"
    output = PROJECT / "Build/font-visibility"
    manifest = json.loads((previous / "text_build.json").read_text(encoding="utf-8"))
    if manifest["buildid"] != "25168589":
        raise ValueError("Unexpected buildid")

    subprocess.run(["dotnet", "build", str(PROJECT / "scripts/FontSupport"), "-c", "Release"], check=True)
    support = PROJECT / "scripts/FontSupport/bin/Release/netstandard2.1/SideAlleyChinese.dll"
    tmp_dll = PROJECT / "Game/Side Alley_Data/Managed/Unity.TextMeshPro.dll"
    verify_dll_bindings(support, tmp_dll)

    output.mkdir(parents=True, exist_ok=False)
    font_source = PROJECT.parents[1] / "Tools/Fonts/NotoSC/NotoSansSC-variable.ttf"
    translated_csv = PROJECT / "side-alley_text_translated.csv"

    for row in manifest["files"]:
        path = row["path"]
        src, dst = previous / path, output / path
        if not src.resolve().is_relative_to(previous.resolve()) or sha(src) != row["sha256"]:
            raise ValueError(f"Unexpected previous file hash: {path}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        if path == "Side Alley_Data/Managed/SideAlleyChinese.dll":
            shutil.copyfile(support, dst)
            row["sha256"] = sha(dst)
        elif path == "Side Alley_Data/SideAlleyChinese.ttf":
            build_chinese_font(font_source, dst, translated_csv, weight=400)
            row["sha256"] = sha(dst)
        else:
            shutil.copyfile(src, dst)
            if sha(dst) != row["sha256"]:
                raise ValueError(f"Copy verification failed: {path}")

    (output / "text_build.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Built and verified {output} ({len(manifest['files'])} targets)")


if __name__ == "__main__":
    main()
