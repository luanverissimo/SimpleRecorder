from PIL import Image, ImageDraw, ImageFilter
from pathlib import Path

S = 256
im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
d.rounded_rectangle((8, 8, 248, 248), radius=58, fill="#111b2c", outline="#465977", width=3)
glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
g = ImageDraw.Draw(glow)
g.rounded_rectangle((93, 46, 163, 171), radius=34, fill=(255, 55, 109, 145))
glow = glow.filter(ImageFilter.GaussianBlur(23))
im = Image.alpha_composite(im, glow)
d = ImageDraw.Draw(im)
d.rounded_rectangle((104, 47, 152, 150), radius=24, fill="#ff4d79")
d.rounded_rectangle((115, 60, 141, 135), radius=13, fill="#fff4f7")
d.arc((80, 77, 176, 188), 0, 180, fill="#e7efff", width=13)
d.rounded_rectangle((122, 179, 134, 212), radius=6, fill="#e7efff")
d.rounded_rectangle((98, 208, 158, 220), radius=6, fill="#e7efff")
Path("assets").mkdir(exist_ok=True)
im.save("assets/SimpleRecorder.ico", format="ICO", sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])
im.save("assets/SimpleRecorder.png")
