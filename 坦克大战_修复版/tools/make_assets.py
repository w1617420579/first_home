# -*- coding: utf-8 -*-
"""生成一套"形状正确"的占位资源，用于在没有原始素材的情况下跑通游戏代码。

关键点不是画得好不好看，而是尺寸必须满足代码里的 subsurface / rect 假设：
  - 坦克图集 96x192 = 4 行方向 x 2 帧 x 48x48
  - appear.png 至少 144x48（代码取 (96,0)-(144,48)）
  - brick/iron 24x24（地图格子 24px）
  - 子弹 12x12
"""
import os
import wave
import struct
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.abspath(__file__))
IMAGE = os.path.join(ROOT, "image")
MUSIC = os.path.join(ROOT, "music")
os.makedirs(IMAGE, exist_ok=True)
os.makedirs(MUSIC, exist_ok=True)


def solid(w, h, color, mark=None):
    im = Image.new("RGBA", (w, h), color)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, w - 1, h - 1], outline=(255, 255, 255, 90))
    if mark:
        d.text((3, 3), mark, fill=(255, 255, 255, 200))
    return im


def atlas(path, base, mark):
    """96x192: 4 行(上/下/左/右) x 2 帧, 每帧 48x48"""
    im = Image.new("RGBA", (96, 192), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for row in range(4):
        for frame in range(2):
            x, y = frame * 48, row * 48
            d.rectangle([x + 4, y + 4, x + 44, y + 44], fill=base,
                        outline=(255, 255, 255, 160))
            d.rectangle([x + 20, y + 8 + 8 * frame, x + 28, y + 30],
                        fill=(255, 255, 255, 150))
            d.text((x + 6, y + 34), "%s%d%d" % (mark, row, frame),
                   fill=(255, 255, 255, 200))
    im.save(path)


# 场景类
solid(630, 630, (28, 30, 34, 255), "BG").save(os.path.join(IMAGE, "background.png"))
solid(24, 24, (170, 90, 50, 255), "B").save(os.path.join(IMAGE, "brick.png"))
solid(24, 24, (150, 155, 165, 255), "I").save(os.path.join(IMAGE, "iron.png"))
solid(48, 48, (220, 200, 60, 255), "H").save(os.path.join(IMAGE, "home.png"))
solid(48, 48, (80, 80, 80, 255), "X").save(os.path.join(IMAGE, "home_destroyed.png"))
solid(48, 48, (200, 60, 60, 255), "BOOM").save(os.path.join(IMAGE, "boom_static.png"))
solid(48, 48, (220, 120, 40, 255), "BOOM").save(os.path.join(IMAGE, "boom_dynamic.png"))

# 出生特效: 3 帧 x 48x48
ap = Image.new("RGBA", (144, 48), (0, 0, 0, 0))
for i in range(3):
    ImageDraw.Draw(ap).ellipse([i * 48 + 8, 8, i * 48 + 40, 40],
                              outline=(255, 240, 120, 255), width=3)
ap.save(os.path.join(IMAGE, "appear.png"))

# 子弹 4 方向
for d in ("up", "down", "left", "right"):
    solid(12, 12, (255, 240, 120, 255), d[0]).save(
        os.path.join(IMAGE, "bullet_%s.png" % d))

# 敌方坦克图集
enemy_colors = {
    "enemy_1": (90, 160, 220, 255),
    "enemy_2": (110, 210, 120, 255),
    "enemy_3": (200, 120, 210, 255),
    "enemy_4": (220, 170, 90, 255),
}
for prefix, color in enemy_colors.items():
    for suffix in ("0", "3"):
        atlas(os.path.join(IMAGE, "%s_%s.png" % (prefix, suffix)), color, prefix[-1] + suffix)
# kind=3 用 enemy_3_1 作初始图，enemy_3_0 / enemy_3_2 作受伤换图
atlas(os.path.join(IMAGE, "enemy_3_1.png"), (200, 120, 210, 255), "31")
atlas(os.path.join(IMAGE, "enemy_3_2.png"), (190, 90, 190, 255), "32")

# 我方坦克图集
for p in ("T1", "T2"):
    for lv in range(3):
        atlas(os.path.join(IMAGE, "tank_%s_%d.png" % (p, lv)),
              (240, 220, 90, 255) if p == "T1" else (110, 220, 200, 255),
              "%s%d" % (p, lv))

# 道具
for name in ("boom", "clock", "gun", "iron", "protect", "star", "tank"):
    solid(32, 32, (60, 180, 200, 255), name[:3]).save(
        os.path.join(IMAGE, "food_%s.png" % name))

# 音频: 0.08s 静音 wav
for name in ("add", "bang", "blast", "fire", "Gunfire", "hit", "start"):
    path = os.path.join(MUSIC, name + ".wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(b"".join(struct.pack("<h", 0) for _ in range(1764)))

print("images:", len(os.listdir(IMAGE)), "sounds:", len(os.listdir(MUSIC)))
