# -*- coding: utf-8 -*-
"""核验修复版：所有 assets.img/snd 引用是否都能定位并真实加载。"""
import os
import re
import sys

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pygame
pygame.init()
pygame.mixer.init()
import assets

here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
refs = {"image": set(), "music": set()}
for fn in os.listdir(here):
    if not fn.endswith(".py"):
        continue
    text = open(os.path.join(here, fn), encoding="utf-8").read()
    for name in re.findall(r'assets\.(?:img|load_image)\("([^"]+)"\)', text):
        refs["image"].add((fn, name))
    for name in re.findall(r'assets\.snd\("([^"]+)"\)', text):
        refs["music"].add((fn, name))

ok, bad = 0, []
for fn, name in sorted(refs["image"]):
    try:
        s = assets.load_image(name)
        assert assets.load_image(name) is s, "缓存未生效: " + name
        print("IMG  %-18s -> %-24s %s" % (fn, name, s.get_size()))
        ok += 1
    except Exception as e:
        bad.append((fn, name, repr(e)))
for fn, name in sorted(refs["music"]):
    try:
        s = pygame.mixer.Sound(assets.snd(name))
        print("SND  %-18s -> %-24s %.2fs" % (fn, name, s.get_length()))
        ok += 1
    except Exception as e:
        bad.append((fn, name, repr(e)))

print("\n引用总数 %d, 成功 %d, 失败 %d" % (len(refs["image"]) + len(refs["music"]), ok, len(bad)))
for b in bad:
    print("  FAIL", b)
sys.exit(1 if bad else 0)
