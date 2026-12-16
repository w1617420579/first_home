# -*- coding: utf-8 -*-
"""统一资源定位。

替代原先散落在各文件里的 r"..\\image\\xxx.png" / r"..\\music\\xxx.wav"：
  * 用 os.path.join 拼接，Windows / Linux / macOS 通用；
  * 以本文件所在目录（即脚本目录）为基准，与"当前工作目录"无关；
  * 同时兼容 PyInstaller 打包后的两种常见布局：
      - onefile: 资源解包到 sys._MEIPASS
      - onedir : 程序在 dist/main/，资源在 dist/image/、dist/music/
  * 找不到时给出明确的候选路径列表，而不是 pygame 含糊的 "No file ... found"。
"""
import os
import sys
from functools import lru_cache


def _candidate_bases():
    here = os.path.dirname(os.path.abspath(__file__))
    bases = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        bases.append(sys._MEIPASS)
    bases.append(here)
    bases.append(os.path.dirname(here))
    bases.append(os.getcwd())  # 最后的兜底：老习惯从任意目录启动
    seen = set()
    for b in bases:
        b = os.path.abspath(b)
        if b not in seen:
            seen.add(b)
            yield b


def _locate(subdir, name):
    tried = []
    for base in _candidate_bases():
        for path in (os.path.join(base, subdir, name), os.path.join(base, name)):
            if os.path.isfile(path):
                return path
            tried.append(path)
    raise FileNotFoundError(
        "缺少资源 %s/%s；已尝试:\n  %s" % (subdir, name, "\n  ".join(tried)))


def img(name):
    """图片资源绝对路径"""
    return _locate("image", name)


def snd(name):
    """音频资源绝对路径"""
    return _locate("music", name)


@lru_cache(maxsize=None)
def load_image(name):
    """解码并缓存图片 Surface。

    原版每造一块砖/一辆坦克都重新 pygame.image.load 一次同一张图；
    这里按文件名缓存，实例之间共享只读 Surface（代码只做 subsurface / blit）。
    """
    import pygame
    return pygame.image.load(img(name))
