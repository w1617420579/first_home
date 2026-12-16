# -*- coding: utf-8 -*-
"""无头(dummy 驱动)运行探针: 按帧号注入键盘/定时事件, 最后注入 QUIT 结束主循环。

用法: python probe.py <工程目录> [帧数] [截图前缀]
"""
import os
import sys
import traceback

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

TARGET = os.path.abspath(sys.argv[1])
N = int(sys.argv[2]) if len(sys.argv) > 2 else 400
SHOT = sys.argv[3] if len(sys.argv) > 3 else None
sys.path.insert(0, TARGET)

frame = [0]
orig_get = pygame.event.get
orig_flip = pygame.display.flip


def scripted_events(f):
    """按帧注入, 覆盖: 移动/开火/双人/作弊键/冷却事件/退出"""
    ev = []
    if f == 3:
        ev.append(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_w, mod=0))
    if f == 10:
        ev.append(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_j, mod=0))
    if f == 12:
        ev.append(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_c, mod=0))  # 不带 Ctrl, 不应退出
    if f == 30:
        ev.append(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_e, mod=0))
    if f == 60:
        ev.append(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1, mod=0))
    if f == 90:
        ev.append(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_UP, mod=0))  # 仅 get_pressed 用, 此处无效但无害
    if f == 120:
        ev.append(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_q, mod=0))
    if f == 150:
        ev.append(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_3, mod=0))
    if f == 180:
        ev.append(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_2, mod=0))
    if f == 210:
        ev.append(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_4, mod=0))
    if f % 20 == 0:
        ev.append(pygame.event.Event(pygame.constants.USEREVENT + 1))
        ev.append(pygame.event.Event(pygame.constants.USEREVENT + 2))
    if f % 100 == 0:
        ev.append(pygame.event.Event(pygame.constants.USEREVENT))  # 补兵
    if f == N:
        ev.append(pygame.event.Event(pygame.QUIT))
    for e in ev:
        pygame.event.post(e)


def patched_get(*a, **kw):
    f = frame[0]
    frame[0] += 1
    scripted_events(f)
    return orig_get(*a, **kw)


def patched_flip():
    orig_flip()
    if SHOT and frame[0] in (2, N // 2, N - 1):
        pygame.image.save(pygame.display.get_surface(),
                          "%s_%04d.png" % (SHOT, frame[0]))


class FastClock:
    """替换 pygame.time.Clock, 去掉 tick 的真实等待, 便于快速跑几千帧"""
    def __init__(self):
        pass
    def tick(self, fps=0):
        return 0
    def tick_busy_loop(self, fps=0):
        return 0
    def get_fps(self):
        return 0


if not os.environ.get("PROBE_REALTIME"):
    pygame.time.Clock = FastClock  # 模块属性可替换(C 类型本身不可写)
pygame.event.get = patched_get
pygame.display.flip = patched_flip

import main as game

print("== probe start: %s, target frames=%d ==" % (TARGET, N))
try:
    game.main()
except SystemExit:
    print("== clean exit via QUIT ==")
except Exception:
    traceback.print_exc()
    print("== RUNTIME ERROR at frame %d ==" % frame[0])
    sys.exit(2)
else:
    print("== main returned unexpectedly ==")
    sys.exit(3)
print("== probe done, frames=%d ==" % frame[0])
