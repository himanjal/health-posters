"""Draw the app icon (a night sky with glowing workout stars) as PNG, .ico and, on a Mac, .icns."""
import os
import random
import shutil
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
S = 1024


def draw() -> Image.Image:
    m = Image.new("L", (S, S), 0)
    ImageDraw.Draw(m).rounded_rectangle([40, 40, S - 40, S - 40], radius=220, fill=255)
    bg = Image.new("RGBA", (S, S), (12, 22, 29, 255))
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([150, 170, S - 150, S - 130], fill=(38, 72, 88, 255))
    bg = Image.alpha_composite(bg, glow.filter(ImageFilter.GaussianBlur(150)))
    stars = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stars)
    rnd = random.Random(11)
    cols = [(255, 111, 156), (247, 197, 72), (180, 148, 245), (92, 198, 242)]
    placed = []
    for i in range(400):                                  # a band of workouts rising from evening to morning
        if len(placed) >= 34:
            break
        t = rnd.random()
        x = 200 + t * 624
        y = 720 - 420 * t + rnd.gauss(0, 50)
        r = rnd.choice([18, 22, 26, 32, 40])
        if any((x - px) ** 2 + (y - py) ** 2 < (r + pr + 6) ** 2 for px, py, pr in placed):
            continue
        placed.append((x, y, r))
        c = cols[len(placed) % 4]
        sd.ellipse([x - r, y - r, x + r, y + r], fill=c + (115,), outline=c + (255,), width=6)
    sky = Image.alpha_composite(Image.alpha_composite(bg, stars.filter(ImageFilter.GaussianBlur(16))), stars)
    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    out.paste(sky, (0, 0), m)
    return out


def main():
    img = draw()
    png = os.path.join(HERE, "icon.png")
    img.save(png)
    img.save(os.path.join(HERE, "icon.ico"), sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    if sys.platform == "darwin" and shutil.which("iconutil"):
        iconset = os.path.join(HERE, "icon.iconset")
        os.makedirs(iconset, exist_ok=True)
        for n in (16, 32, 128, 256, 512):
            img.resize((n, n), Image.LANCZOS).save(os.path.join(iconset, f"icon_{n}x{n}.png"))
            img.resize((n * 2, n * 2), Image.LANCZOS).save(os.path.join(iconset, f"icon_{n}x{n}@2x.png"))
        subprocess.run(["iconutil", "-c", "icns", iconset, "-o", os.path.join(HERE, "icon.icns")], check=True)
    print("icons written")


if __name__ == "__main__":
    main()
