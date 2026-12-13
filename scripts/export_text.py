from collections import Counter
import json
from pathlib import Path
import re
import sys

project = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project.parents[1] / "Tools" / "localization"))
from workflow_resource_occurrences import export_occurrences

analysis = project / "Analysis"
data = json.loads((analysis / "managed.json").read_text(encoding="utf-8"))
scene = json.loads((analysis / "scene-text.json").read_text(encoding="utf-8"))
calls = data["calls"]
records = {}
context = {}
stats = Counter()


def append(location, source, group, **metadata):
    if not isinstance(source, str) or not source.strip():
        return
    if location in records:
        if records[location]["source"] != source:
            raise ValueError(f"Inconsistent IL source: {location}")
        return
    records[location] = {"resource": location, "source": source}
    context[str(len(records))] = {"resource": location, "group": group, **metadata}
    stats[metadata["text_type"]] += 1


def operands(call, index):
    return call["values"][index] or []


def integer_arguments(call):
    return {op["value"] for op in operands(call, 0) if type(op["value"]) is int}


def story_group(name):
    match = re.search(r"story\d+", name)
    return match.group() if match else name


def add_arg(call, index, kind, **details):
    method_prefix = call["location"].rsplit("/", 1)[0]
    for op in operands(call, index):
        append(f"{method_prefix}/{op['offset']:04x}", op["value"],
               story_group(call["method"]), text_type=kind, **details)


speaker_labels = {
    call["method"]: next(op["value"] for op in operands(call, 1) if isinstance(op["value"], str))
    for call in calls if call["target"] == "addSpeaker"
}
choice_nodes = set().union(*(integer_arguments(call) for call in calls if call["target"] == "addChoice"))
pac_nodes = set().union(*(integer_arguments(call) for call in calls
                         if call["target"] in {"addPac", "addNav", "addMap", "addCutscene"}))
assert not choice_nodes & pac_nodes, "A node is used for both visible choices and hotspot keys"
for call in calls:
    target = call["target"]
    nodes = integer_arguments(call) if call["values"] and call["values"][0] is not None else set()
    stage = {"scene": ", ".join(map(str, sorted(nodes)))} if nodes else {}
    if target in speaker_labels:
        add_arg(call, 1, "dialogue", speaker=speaker_labels[target], **stage)
    elif target == "addSpeaker":
        add_arg(call, 1, "speaker_name")
        add_arg(call, 2, "dialogue", **stage)
    elif target == "addMe":
        add_arg(call, 1, "narration", speaker="Dave", **stage)
    elif target == "addChoice":
        add_arg(call, 2, "narration", **stage)
    elif target == "addOpt" and (nodes & choice_nodes or call["method"] == "fight"):
        add_arg(call, 2, "choice", **stage)

# These literals are assigned to displayed option text or concatenated into
# displayed failure messages. The save timestamp prefix is also displayed.
display_literals = {
    ("died", "\n\nYou have died. Your mission has failed."),
    ("failed", "\n\nYour mission has failed."),
    ("<died>b__0", "Or has it?"),
    ("<died>b__0", "Return to the main menu."),
    ("<failed>b__0", "Or has it?"),
    ("<failed>b__0", "Return to the main menu."),
    ("ExtractSaveGameInfo", "Started "),
}
matched = set()
for item in data["literals"]:
    key = item["method"], item["source"]
    if key in display_literals:
        matched.add(key)
        append(item["location"], item["source"], "runtime_ui", text_type="interface")
assert matched == display_literals

for row in scene:
    hierarchy, source = row["scene"], row["source"]
    parts = hierarchy.split("/")
    if any(name in parts for name in ("PromotionAndExperimenting", "HubForDevelopment", "HubForDevelopmentButtons")):
        continue
    if hierarchy.startswith("Canvas/MetaGame/LoadGameScreen/SaveSlots/") and parts[-1] == "Text (TMP)":
        continue
    if hierarchy.startswith("Canvas/InGame/MainGameScreen/UI/Choice/OptionButtons/") and parts[-1] == "Text (TMP)":
        continue
    if not re.search(r"[A-Za-z]{2}", source):
        continue
    if re.fullmatch(r"[A-Z]{2,5}\d+[A-Z0-9]*", source.strip()):
        continue
    role = "interface" if "/MetaGame/" in hierarchy else "scene_text"
    if row["group"] != "TMPro.TextMeshProUGUI":
        role = "chapter_title"
    append(row["resource"], source, role, text_type=role, scene="/".join(parts[-5:]))

source_file = project / "side-alley_text.csv"
context_file = source_file.with_suffix(".context.json")
if context_file.exists():
    raise FileExistsError(context_file)
export_occurrences(records.values(), source_file, source_file.with_suffix(".mapping.json"))
context_file.write_text(json.dumps(context, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(dict(stats))
print(f"{len(records)} occurrences, {len(set(r['source'] for r in records.values()))} unique source strings")
