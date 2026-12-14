"""Render a typed command plus its ANSI output as an animated terminal GIF.

    commitlens --color always ... > out.ansi
    python scripts/render_gif.py out.ansi 'commitlens --since "1 year ago"' docs/demo.gif

Needs Pillow (pip install Pillow). Uses macOS's Menlo font by default; pass
--font to point at another monospace .ttf/.ttc.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BG = (13, 17, 23)
BAR = (22, 27, 34)
FG = (201, 209, 217)
COLORS = {
    "dim": (125, 133, 144),
    "bold": (240, 246, 252),
    "red": (255, 123, 114),
    "yellow": (227, 179, 65),
    "green": (63, 185, 80),
    "blue": (121, 192, 255),
}
SGR = re.compile(r"\033\[([\d;]*)m")


def parse_ansi(text: str) -> list[list[tuple[str, str | None]]]:
    """Split ANSI text into lines of (text, style) segments."""
    codes = {"1": "bold", "2": "dim", "1;31": "red", "1;33": "yellow", "1;32": "green"}
    lines = []
    for raw in text.rstrip("\n").split("\n"):
        segs, style, pos = [], None, 0
        for m in SGR.finditer(raw):
            if m.start() > pos:
                segs.append((raw[pos : m.start()], style))
            style = None if m.group(1) in ("", "0") else codes.get(m.group(1), style)
            pos = m.end()
        if pos < len(raw):
            segs.append((raw[pos:], style))
        lines.append(segs)
    return lines


class Term:
    def __init__(self, font_path: str, size: int, cols: int, rows: int):
        self.font = ImageFont.truetype(font_path, size, index=0)
        self.bold = ImageFont.truetype(font_path, size, index=1)
        self.cw = self.font.getlength("M")
        self.lh = round(size * 1.45)
        self.pad = 24
        self.bar = 36
        self.w = round(self.pad * 2 + self.cw * cols)
        self.h = self.bar + self.pad * 2 + self.lh * rows

    def frame(self, lines, cursor: tuple[int, int] | None = None) -> Image.Image:
        img = Image.new("RGB", (self.w, self.h), BG)
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, self.w, self.bar], fill=BAR)
        for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
            x, y = 20 + i * 20, self.bar // 2
            d.ellipse([x - 6, y - 6, x + 6, y + 6], fill=c)
        title = "acme-api — zsh"
        d.text(((self.w - self.font.getlength(title)) / 2, self.bar / 2), title, font=self.font, fill=COLORS["dim"], anchor="lm")
        for row, segs in enumerate(lines):
            x = self.pad
            y = self.bar + self.pad + row * self.lh
            for text, style in segs:
                font = self.bold if style in ("bold", "red", "yellow", "green") else self.font
                d.text((x, y), text, font=font, fill=COLORS.get(style, FG))
                x += self.cw * len(text)
        if cursor:
            col, row = cursor
            x = self.pad + col * self.cw
            y = self.bar + self.pad + row * self.lh
            d.rectangle([x, y + 1, x + self.cw - 1, y + self.lh - 4], fill=FG)
        return img


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ansi_file")
    ap.add_argument("command")
    ap.add_argument("output")
    ap.add_argument("--prompt", default="~/code/acme-api $ ")
    ap.add_argument("--font", default="/System/Library/Fonts/Menlo.ttc")
    ap.add_argument("--size", type=int, default=15)
    args = ap.parse_args()

    output = parse_ansi(Path(args.ansi_file).read_text())
    prompt_seg = [(args.prompt, "blue")]
    cols = max(len(args.prompt) + len(args.command), *(sum(len(t) for t, _ in l) for l in output)) + 1
    rows = len(output) + 3
    term = Term(args.font, args.size, cols, rows)

    frames: list[tuple[Image.Image, int]] = []
    plen = len(args.prompt)
    for blink in range(2):
        frames.append((term.frame([prompt_seg], (plen, 0)), 450))
        frames.append((term.frame([prompt_seg]), 350))
    for i in range(1, len(args.command) + 1):
        typed = [prompt_seg + [(args.command[:i], None)]]
        frames.append((term.frame(typed, (plen + i, 0)), 45))
    command_line = prompt_seg + [(args.command, None)]
    frames.append((term.frame([command_line]), 500))
    # Reveal output a few lines at a time, then hold on the full result.
    shown = [command_line]
    for start in range(0, len(output), 3):
        shown = [command_line] + output[: start + 3]
        frames.append((term.frame(shown), 40))
    final = shown + [[], prompt_seg]
    frames.append((term.frame(final, (plen, len(final) - 1)), 6000))

    palette_src = frames[-1][0].quantize(colors=256, method=Image.Quantize.FASTOCTREE)
    images = [f.quantize(palette=palette_src, dither=Image.Dither.NONE) for f, _ in frames]
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    images[0].save(
        args.output,
        save_all=True,
        append_images=images[1:],
        duration=[ms for _, ms in frames],
        loop=0,
        optimize=True,
        disposal=1,
    )
    print(f"{args.output}: {term.w}x{term.h}, {len(images)} frames")


if __name__ == "__main__":
    main()
