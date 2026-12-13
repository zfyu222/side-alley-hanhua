"""Replace the full English handwriting on the Side Alley boss note."""
import argparse
import csv
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from fontTools.ttLib import TTFont

from render_overlays import FONT, PROJECT, digest, load_image, pixel_hash, read_json, write_json
from patch_qa import budget_root, verified

WORK = PROJECT / "ImageText/work"
SEED = PROJECT / "ImagePatch/confirmed-placements/IMAGE_PATCH_MANIFEST.json"
TEXT = PROJECT / "side-alley_images_text_translated.csv"
REGION = (446, 385, 1558, 1163)
BODY_FONT_SIZE = 90


def turn(image, transform, flags=cv2.INTER_LINEAR):
    return cv2.warpAffine(image, transform, (image.shape[1], image.shape[0]), flags=flags)


def align(source):
    array = np.asarray(source)
    height, width = array.shape[:2]
    transform = cv2.getRotationMatrix2D((width / 2, height / 2), -12, 1)
    return array, turn(array, transform), cv2.invertAffineTransform(transform)


def clean_note(source):
    original, straight, inverse = align(source)
    x0, y0, x1, y1 = REGION
    closed = cv2.morphologyEx(straight, cv2.MORPH_CLOSE,
                              cv2.getStructuringElement(cv2.MORPH_RECT, (105, 1)))
    closed = cv2.GaussianBlur(closed, (9, 1), 0)
    delta = closed.astype(np.int16) - straight.astype(np.int16)
    selected = ((delta[:, :, :3].min(axis=2) > 9) | (delta[:, :, 3] > 4)).astype(np.uint8) * 255
    selected = cv2.dilate(selected, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 9)))
    mask = np.zeros(selected.shape, np.uint8)
    mask[y0:y1, x0:x1] = selected[y0:y1, x0:x1]
    known = (mask == 0).astype(np.float32)
    weight = cv2.GaussianBlur(known, (0, 0), 17)
    color = cv2.GaussianBlur(straight[:, :, :3].astype(np.float32) * known[:, :, None], (0, 0), 17)
    cleaned_rgb = np.rint(color / np.maximum(weight[:, :, None], .001)).clip(0, 255).astype(np.uint8)
    # Sample the rules from the unmarked right margin and extend their slight slope.
    alpha_profile = np.percentile(straight[:, 1640:1680, 3], 25, axis=1)
    y, x = np.indices(mask.shape, dtype=np.float32)
    ruled_alpha = np.interp(y + .004 * (x - 1660), np.arange(mask.shape[0]), alpha_profile)
    cleaned = np.dstack((cleaned_rgb, ruled_alpha.round().astype(np.uint8)))
    mask = cv2.GaussianBlur(mask, (9, 7), 0)
    restored = turn(cleaned, inverse)
    blend = turn(mask, inverse)[:, :, None] / 255
    repaired = np.rint(restored * blend + original * (1 - blend)).astype(np.uint8)
    return Image.fromarray(repaired), Image.fromarray(turn(mask, inverse))


def draw_note(source, text):
    original, straight, inverse = align(source)
    greeting, body, signature = text.split("\n")
    first, rest = body.split("，", 1)
    lines = [greeting, first + "，", rest, signature]
    assert "\n".join((lines[0], "".join(lines[1:3]), lines[3])) == text
    with TTFont(FONT) as source_font:
        glyphs = source_font.getBestCmap()
        assert all(c.isspace() or ord(c) in glyphs for c in text)
    overlay = Image.new("RGBA", source.size)
    painter = ImageDraw.Draw(overlay)
    positions = [(480, 492), (480, 637), (480, 779), (1489, 1109)]
    for (x, y), line, size, anchor in zip(positions, lines, [94, BODY_FONT_SIZE, BODY_FONT_SIZE, 84],
                                         ["ls", "ls", "ls", "rs"], strict=True):
        font = ImageFont.truetype(str(FONT), size)
        font.set_variation_by_axes([540])
        painter.text((x, y), line, font=font, fill=(53, 49, 45, 255), anchor=anchor)
    layer = turn(np.asarray(overlay), inverse)
    if np.any((layer[:, :, 3] > 10) & (original[:, :, 3] < 170)):
        raise ValueError("Chinese text moved beyond the ruled paper")
    return Image.alpha_composite(source, Image.fromarray(layer)), lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--clean-qa", type=Path, help="Approved cleanup QA directory. Omit to produce cleanup only.")
    parser.add_argument("--clean", type=Path, help="Cleanup patch associated with --clean-qa.")
    args = parser.parse_args()
    seed = read_json(SEED)
    if digest(TEXT.read_bytes()) != seed["translation_sha256"]:
        raise ValueError("The formal image translation changed")
    row, = [e for e in seed["entries"] if e["csv_row"] == 80
            and any(s["provenance"]["path_id"] == 72 for s in e["sources"])]
    with TEXT.open(encoding="utf-8-sig", newline="") as file:
        assert list(csv.reader(file))[79] == [row["text"]]
    key = row["image_id"]
    source_path = WORK / "images" / f"{key}.png"
    original = load_image(source_path)
    assert pixel_hash(original) == key
    rel = f"images/{key}.png"
    rendering = dict(background_mode="stroke_erase", font_size=BODY_FONT_SIZE, warnings=[])
    record = dict(row, source_box=row["box"], box=[267,210,1667,1300], rendering=rendering)
    (args.out / "images").mkdir(parents=True)
    if args.clean_qa:
        snap = verified(args.clean_qa)
        manifest = args.clean / "IMAGE_PATCH_MANIFEST.json"
        proof, = snap["images"]
        ledger = read_json(budget_root(args.clean_qa) / "agent_budget.json")
        if (snap["binding"]["phase"] != "cleanup" or snap["binding"]["manifest_hash"] != digest(manifest.read_bytes())
                or proof["errors"] or proof["image_id"] != key or Path(proof["target"]) != (args.clean / rel).resolve()
                or not any(r["image_id"] == key and r["snapshot_hash"] == snap["snapshot_hash"]
                           and r["content"]["decision"] == "pass" for r in ledger["reviews"])):
            raise ValueError("The cleanup snapshot requires visual approval")
        image, lines = draw_note(load_image(args.clean / rel), row["text"])
        rendering.update(lines=lines, cleanup_snapshot=snap["snapshot_hash"])
        stage = "final"
    else:
        image, mask = clean_note(original)
        mask.save(args.out / "brush-mask.png")
        stage = "cleanup"
    output = args.out / rel
    image.save(output)
    write_json(args.out / "IMAGE_PATCH_MANIFEST.json",
               dict(schema=1, stage=stage, mode="texture", status=f"awaiting_{stage}_qa",
                    entries=[record], files=[dict(image_id=key, path=rel, sha256=digest(output.read_bytes()))]))


if __name__ == "__main__":
    main()
