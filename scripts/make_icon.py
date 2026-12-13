"""Draw assets/processai.ico (a tiny flowchart: box -> diamond -> box). Run once; the .ico is committed."""

from pathlib import Path

from PIL import Image, ImageDraw

S = 256
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle([8, 8, S - 8, S - 8], radius=48, fill=(29, 78, 216, 255))
white = (255, 255, 255, 255)
d.rounded_rectangle([78, 30, 178, 70], radius=10, fill=white)          # start box
d.line([128, 70, 128, 96], fill=white, width=10)
d.polygon([(128, 96), (178, 128), (128, 160), (78, 128)], fill=(253, 230, 138, 255))  # decision
d.line([128, 160, 128, 186], fill=white, width=10)
d.rounded_rectangle([78, 186, 178, 226], radius=10, fill=white)        # end box
out = Path(__file__).resolve().parents[1] / "assets" / "processai.ico"
out.parent.mkdir(exist_ok=True)
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
img.save(out.with_suffix(".png"))
print("wrote", out)
