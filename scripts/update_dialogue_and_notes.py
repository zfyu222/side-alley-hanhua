"""Build Build/dialogue-and-notes combining RobertNote scene fixes, static font, and slowPrint/atlas fixes."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from build_patch import PROJECT, TOOLS, approved, ResourceResolver, sha


def verify_managed_and_support(patched_game_dll: Path, support_dll: Path, tmp_dll: Path):
    dnspy = TOOLS / "dnSpy-net-win64/bin/dnSpy.Console.exe"
    support_src = subprocess.check_output(
        [str(dnspy), "-t", "SideAlleyChinese.FontSupport", str(support_dll), "--no-color"],
        text=True, errors="replace",
    )
    for required in (
        "public static void Install()",
        "public static string[] Split(",
        "public static string Join(",
        "public static void StartPrint(",
        "SanitizeFallbackMaterials",
        "AdjustLineSpacing",
        "4096",
    ):
        if required not in support_src:
            raise ValueError(f"Missing expected code in SideAlleyChinese.dll: {required}")

    gm_src = subprocess.check_output(
        [str(dnspy), "-t", "GameManager", str(patched_game_dll), "--no-color"],
        text=True, errors="replace",
    )
    for required in (
        "FontSupport.Install();",
        "FontSupport.StartPrint(this, this.printText(textObject, textLine, lettersPerSecond, delay), textObject);",
        "FontSupport.Split(",
        "FontSupport.Join(",
        "public GameObject preventInteractionDuringPrintText;",
        "public GameObject pulsingMarker;",
    ):
        if required not in gm_src:
            raise ValueError(f"Missing expected hook/field in patched Assembly-CSharp.dll: {required}")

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
    previous = PROJECT / "Build/robert-notes"
    output = PROJECT / "Build/dialogue-and-notes"
    manifest = json.loads((previous / "text_build.json").read_text(encoding="utf-8"))
    if manifest["buildid"] != "25168589":
        raise ValueError("Unexpected buildid")

    source = PROJECT / "side-alley_text.csv"
    formal = PROJECT / "side-alley_text_translated.csv"
    validation = PROJECT / "TranslateFiles/reports/final_validation.json"
    _, _, lineage = approved(source, formal, validation)
    if manifest["lineage"] != lineage:
        raise ValueError("Lineage mismatch with formally approved translation")

    resolver = ResourceResolver(source, formal, mapping_path=source.with_suffix(".mapping.json"))
    managed = []
    for key, index in resolver.mapping.items():
        original = resolver.sources[index]
        target = resolver.resolve(key, original)
        if key.startswith("Managed/Assembly-CSharp.dll#"):
            token, offset = key.split("#", 1)[1].split("/")
            managed.append({"Token": token, "Offset": offset, "Source": original, "Translation": target})
    resolver.finish()
    if len(managed) != manifest["managed"]:
        raise ValueError(f"Unexpected managed edit count: {len(managed)}")

    subprocess.run(["dotnet", "build", str(PROJECT / "scripts/FontSupport"), "-c", "Release"], check=True)
    support = PROJECT / "scripts/FontSupport/bin/Release/netstandard2.1/SideAlleyChinese.dll"

    output.mkdir(parents=True, exist_ok=False)
    edits_file = output / "managed_edits.json"
    edits_file.write_text(json.dumps(managed, ensure_ascii=False), encoding="utf-8")

    orig_dll = PROJECT / "Backup/original-build-25168589/Side Alley_Data/Managed/Assembly-CSharp.dll"
    dll_row = next(r for r in manifest["files"] if r["path"] == "Side Alley_Data/Managed/Assembly-CSharp.dll")
    if sha(orig_dll) != dll_row["original_sha256"]:
        raise ValueError("Original Assembly-CSharp.dll hash mismatch")

    for row in manifest["files"]:
        path = row["path"]
        src, dst = previous / path, output / path
        if not src.resolve().is_relative_to(previous.resolve()) or sha(src) != row["sha256"]:
            raise ValueError(f"Unexpected previous file hash: {path}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        if path == "Side Alley_Data/Managed/Assembly-CSharp.dll":
            subprocess.run([
                "dotnet", "run", "--project", str(PROJECT / "scripts/ManagedText"), "-c", "Release", "--",
                "patch", str(orig_dll.resolve()), str(edits_file.resolve()), str(dst.resolve()), str(support.resolve()),
            ], check=True)
            row["sha256"] = sha(dst)
        elif path == "Side Alley_Data/Managed/SideAlleyChinese.dll":
            shutil.copyfile(support, dst)
            row["sha256"] = sha(dst)
        else:
            shutil.copyfile(src, dst)
            if sha(dst) != row["sha256"]:
                raise ValueError(f"Copy verification failed: {path}")

    verify_managed_and_support(
        output / "Side Alley_Data/Managed/Assembly-CSharp.dll",
        output / "Side Alley_Data/Managed/SideAlleyChinese.dll",
        PROJECT / "Game/Side Alley_Data/Managed/Unity.TextMeshPro.dll",
    )

    (output / "text_build.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Built and verified {output} ({len(manifest['files'])} targets)")


if __name__ == "__main__":
    main()
