"""Builds jarvis.ico from the reactor art."""
from PIL import Image, ImageDraw, ImageFilter

art = Image.open("art/base_cyan.png").convert("RGBA")
art.alpha_composite(Image.open("art/ring_cyan.png").convert("RGBA"))
art = art.crop((8, 8, 1092, 1092)).resize((1024, 1024), Image.LANCZOS)

icon = Image.new("RGBA", (1024, 1024))
ImageDraw.Draw(icon).ellipse((6, 6, 1018, 1018), fill=(3, 12, 22, 255), outline=(40, 200, 255, 255), width=14)
glow = Image.new("RGBA", icon.size)
ImageDraw.Draw(glow).ellipse((300, 300, 724, 724), fill=(20, 170, 255, 130))
icon.alpha_composite(glow.filter(ImageFilter.GaussianBlur(80)))
icon.alpha_composite(art)
icon.save("jarvis.png")
icon.save("jarvis.ico", sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
