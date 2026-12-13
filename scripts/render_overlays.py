"""Render hash-bound Side Alley texture captions with feathered, local translucency."""
import argparse
from collections import defaultdict
import csv
import math
from pathlib import Path
import re
import sys

import cv2
import numpy as np
from fontTools.ttLib import TTFont
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

PROJECT = Path(__file__).resolve().parents[1]
TOOLS = PROJECT.parents[1] / "Tools"
sys.path.insert(0, str(TOOLS / "image_text"))
from core import digest, load_image, pixel_hash, read_json, write_json

FONT = TOOLS / "Fonts/NotoSC/NotoSansSC-variable.ttf"
SCALE = 3
NO_LINE_START = frozenset("，、。；：！？）》」】”’.,:;!?")
NO_LINE_END = frozenset("（《「【“‘")


def wrap(text, font, width):
    lines = []
    for paragraph in text.split("\n"):
        current = ""
        for token in re.findall(r"[a-zA-Z0-9]+(?:[.][a-zA-Z0-9]+)*|.", paragraph):
            if (current and font.getlength(current + token) > width
                    and token not in NO_LINE_START):
                if current[-1] in NO_LINE_END:
                    lines.append(current[:-1])
                    current = current[-1]
                else:
                    lines.append(current)
                    current = ""
            current += token
        lines.append(current)
    return lines


def layout(text, max_size, width, height):
    for size in range(max_size, 6, -1):
        font = ImageFont.truetype(str(FONT), size * SCALE)
        font.set_variation_by_axes([620])
        lines = wrap(text, font, width * SCALE)
        spacing = max(1, round(size * SCALE * 0.14))
        ascent, descent = font.getmetrics()
        step = round((ascent + descent) * .78) + spacing
        bounds = [font.getbbox(line) for line in lines]
        ink_top = min(box[1] + i * step for i, box in enumerate(bounds))
        ink_bottom = max(box[3] + i * step for i, box in enumerate(bounds))
        if (ink_bottom - ink_top <= height * SCALE
                and all(box[2] - box[0] <= width * SCALE for box in bounds)):
            return size, font, lines, bounds, step, ink_top, ink_bottom
    raise ValueError(f"Caption cannot fit in {width}x{height}: {text[:32]}")


def tone_down(image, rect, style):
    if style.get("keep_ink"):
        return
    patch = image.crop(rect)
    # Remove high-frequency legibility while retaining most of the texture and its original color.
    radius = max(1.4, min(11, min(patch.size) * .10))
    rgb = patch.convert("RGB")
    if style.get("ink") in ("dark", "light"):
        diameter = min(37, 2 * int(radius * 1.5) + 1)
        first, second = ((ImageFilter.MaxFilter, ImageFilter.MinFilter)
                         if style["ink"] == "dark"
                         else (ImageFilter.MinFilter, ImageFilter.MaxFilter))
        softened = rgb.filter(first(diameter)).filter(second(diameter))
        softened = Image.blend(softened, softened.filter(ImageFilter.GaussianBlur(radius/3)), .28)
    else:
        softened = rgb.filter(ImageFilter.GaussianBlur(radius))
    mask = Image.new("L", patch.size)
    pad = max(1, round(min(patch.size) * .075))
    ImageDraw.Draw(mask).rounded_rectangle((pad, pad, patch.width-pad-1, patch.height-pad-1),
                                           radius=pad, fill=style.get("suppression", 171))
    mask = mask.filter(ImageFilter.GaussianBlur(pad * .65))
    tone = Image.composite(softened, rgb, mask).convert("RGBA")
    tone.putalpha(patch.getchannel("A"))
    image.paste(tone, rect[:2])


def caption(text, rect, style):
    x0, y0, x1, y1 = rect
    width, height = x1 - x0, y1 - y0
    padding = max(2, min(12, int(min(width, height) * .09)))
    size, font, lines, bounds, step, ink_top, ink_bottom = layout(
        text, style["size"], width - padding * 2, height - padding * 2)
    dim = (width * SCALE, height * SCALE)
    mask = Image.new("L", dim)
    p = max(2, padding * SCALE // 2)
    if style["alpha"]:
        ImageDraw.Draw(mask).rounded_rectangle((p, p, dim[0] - p - 1, dim[1] - p - 1),
                                               radius=p*2, fill=style["alpha"])
        mask = mask.filter(ImageFilter.GaussianBlur(p * .73))
    layer = Image.new("RGBA", dim)
    layer.putalpha(mask)
    draw = ImageDraw.Draw(layer)
    top = (dim[1] - ink_bottom - ink_top) // 2
    for i, (line, bbox) in enumerate(zip(lines, bounds, strict=True)):
        left = (padding * SCALE if style.get("align") == "left"
                else (dim[0] - bbox[2] + bbox[0]) // 2) - bbox[0]
        draw.text((left, top + i * step), line, font=font,
                  fill=(*style.get("color", [250, 244, 225]), 255),
                  stroke_width=2 if size >= 30 else 1, stroke_fill=(22, 17, 13, 255))
    layer = layer.rotate(-style.get("angle", 0), Image.Resampling.BICUBIC, expand=True)
    layer = layer.resize((round(layer.width / SCALE), round(layer.height / SCALE)), Image.Resampling.LANCZOS)
    return layer, size, lines


def fit_inside(rect, layer, size):
    x0, y0, x1, y1 = rect
    left, top = (x0+x1-layer.width)//2, (y0+y1-layer.height)//2
    if not (0 <= left and 0 <= top and left+layer.width <= size[0] and top+layer.height <= size[1]):
        raise ValueError(f"Caption moved outside texture: {rect}")
    return left, top, left+layer.width, top+layer.height


def render_image(source, entries, styles):
    image = source.copy()
    original_alpha = source.getchannel("A")
    material = None
    records = []
    for e in entries:
        style = styles[str(e["csv_row"])]
        if not 0 <= style["alpha"] <= 115:
            raise ValueError("The black overlay must leave most of the original visible")
        rect = style.get("box", [math.floor(v) if i < 2 else math.ceil(v)
                                 for i, v in enumerate(e["box"])])
        if "clear_box" in style:
            clear = style["clear_box"]
            image.paste((0, 0, 0, 0), clear)
        layer, size, lines = caption(e["text"], rect, style)
        area = fit_inside(rect, layer, image.size)
        if not style.get("decal"):
            if original_alpha.crop(area).getextrema()[0] < 255:
                if material is None:
                    opaque = (np.asarray(original_alpha) > 96).astype(np.uint8)
                    contours, _ = cv2.findContours(opaque, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                    cv2.drawContours(opaque, contours, -1, 255, cv2.FILLED)
                    material = Image.fromarray(opaque)
                alpha = material.crop(area)
                # Full glyphs must sit on the physical material rather than float beyond its rim.
                clipped = ImageChops.subtract(layer.getchannel("A"), alpha)
                if clipped.point(lambda a: 255 if a > 145 else 0).getbbox():
                    raise ValueError(f"Text crosses the visible material: row {e['csv_row']} at {area}")
                layer.putalpha(ImageChops.multiply(layer.getchannel("A"), alpha))
            tone_down(image, rect, style)
        image.alpha_composite(layer, area[:2])
        changes = style.get("clear_box", rect)
        bounds = [min(area[0], changes[0]), min(area[1], changes[1]),
                  max(area[2], changes[2]), max(area[3], changes[3])]
        records.append(dict(e, source_box=e["box"], box=bounds,
                            rendering=dict(background_mode="localized_translucent_overlay"
                                           if style["alpha"] else "decal",
                                           maximum_black_alpha=style["alpha"], angle=style.get("angle",0),
                                           font_size=size, lines=lines, warnings=[])))
    return image, records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    work = PROJECT / "ImageText/work"
    seed = read_json(PROJECT / "ImagePatch/confirmed-placements/IMAGE_PATCH_MANIFEST.json")
    source = PROJECT / "side-alley_images_text.csv"
    target = PROJECT / "side-alley_images_text_translated.csv"
    mapping = source.with_suffix(".mapping.json")
    validation = read_json(PROJECT / "TranslateFiles/image-text/TranslateFiles/reports/final_validation.json")
    hashes = {key: digest(path.read_bytes()) for key, path in (
        ("source_sha256", source), ("translation_sha256", target), ("mapping_sha256", mapping))}
    if (any(seed[key] != value for key, value in hashes.items())
            or validation["status"] != "passed" or validation["semantic_review"] != "full"
            or any(validation[key] != hashes[key] for key in ("source_sha256", "translation_sha256"))):
        raise ValueError("Image inputs differ from the frozen formal translation")
    with target.open(encoding="utf-8-sig", newline="") as file:
        translations = [row[0] for row in csv.reader(file)]
    styles = read_json(PROJECT / "ImageText/overlay-styles.json")
    groups = defaultdict(list)
    for e in seed["entries"]:
        paths = {origin["provenance"]["path_id"] for origin in e["sources"]
                 if origin["provenance"]["asset_file"] == "sharedassets1.assets"}
        ids = {str(path) for path in paths} & styles.keys()
        if ids:
            asset, = ids
            if translations[e["csv_row"] - 1] != e["text"]:
                raise ValueError("Frozen translation row differs from the original placement")
            groups[asset].append(e)
    if styles.keys() != groups.keys():
        raise ValueError("Overlay styles do not cover the specified textures")
    with TTFont(FONT) as font:
        missing = {c for group in groups.values() for e in group for c in e["text"]
                   if not c.isspace() and ord(c) not in font.getBestCmap()}
    if missing:
        raise ValueError(f"Missing glyphs: {''.join(sorted(missing))}")
    (args.out / "images").mkdir(parents=True)
    entries, files, failures = [], [], {}
    for asset, group in groups.items():
        key, = {e["image_id"] for e in group}
        source = load_image(work / "images" / f"{key}.png")
        if pixel_hash(source) != key:
            raise ValueError("Original texture data changed")
        try:
            image, rendered = render_image(source, group, styles[asset])
        except ValueError as error:
            failures[asset] = str(error)
            continue
        rel = f"images/{key}.png"
        image.save(args.out / rel)
        files.append(dict(image_id=key, path=rel, sha256=digest((args.out / rel).read_bytes())))
        entries.extend(rendered)
    write_json(args.out / "IMAGE_PATCH_MANIFEST.json",
               dict(schema=1, stage="final", mode="texture", status="awaiting_final_qa",
                    entries=entries, files=files, failures=failures, **hashes, font_sha256=digest(FONT.read_bytes())))
    print(f"{len(files)} textures, {len(entries)} text regions, pending: {failures}")


if __name__ == "__main__":
    main()
