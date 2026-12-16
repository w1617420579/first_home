# -*- coding: utf-8 -*-
"""整帧性能基准。用法：

    python benchmark.py                      # 只测优化版
    python benchmark.py <原版目录路径>        # 额外对比原版整帧耗时

原版写死了 './STCAIYUN.ttf'（实际文件是 'STCAIYUN.TTF'），在大小写敏感的
系统上会直接崩；基准脚本会临时建一个同名软链/副本，跑完即删，不改动原版。
"""
import os
import sys
import subprocess

ROOT = os.path.dirname(os.path.abspath(__file__))
ENV = dict(os.environ, SDL_VIDEODRIVER='dummy', SDL_AUDIODRIVER='dummy')

PROBE = r'''
import time, pygame
import plane_sprites as ps
from plane_main import PlaneGame

g = PlaneGame()
eh = g._PlaneGame__event_handler
cc = g._PlaneGame__check_collide
us = g._PlaneGame__update_sprites
# 固定负载：6 架敌机、3 个补给、若干英雄子弹
for _ in range(6):
    e = ps.Enemy(1)
    e.rect.bottom = 120
    g.enemy_group.add(e)
    g.bars.append(e.bar)
for _ in range(3):
    b = ps.Buff1()
    b.rect.bottom = 200
    g.buff1_group.add(b)
for _ in range(4):
    pygame.event.post(pygame.event.Event(ps.HERO_FIRE_EVENT))
eh(); cc(); us()
t0 = time.perf_counter()
for i in range(300):
    if i % 30 == 0:
        pygame.event.post(pygame.event.Event(ps.HERO_FIRE_EVENT))
    eh(); cc(); us(); pygame.display.update()
ms = (time.perf_counter() - t0) / 300 * 1000
print("BENCH_RESULT %.4f" % ms)
'''


def run(cwd, label, orig=False):
    link = None
    if orig:
        target = os.path.join(cwd, 'STCAIYUN.ttf')
        if not os.path.exists(target):
            src = os.path.join(cwd, 'STCAIYUN.TTF')
            if os.path.isfile(src):
                try:
                    os.symlink('STCAIYUN.TTF', target)
                    link = target
                except OSError:
                    import shutil
                    shutil.copyfile(src, target)
                    link = target
    try:
        p = subprocess.run([sys.executable, '-c', PROBE], cwd=cwd, env=ENV,
                           capture_output=True, text=True, timeout=120)
        out = p.stdout.strip().splitlines()
        val = next((float(l.split()[1]) for l in out if l.startswith('BENCH_RESULT')), None)
        if val is None:
            print('%s: 基准失败\n%s' % (label, (p.stderr or p.stdout)[-800:]))
            return None
        print('%-12s 平均整帧 %.3f ms   (60fps 预算 16.7 ms)' % (label, val))
        return val
    finally:
        if link and os.path.islink(link):
            os.unlink(link)
        elif link and os.path.isfile(link):
            os.unlink(link)


def main():
    opt = run(ROOT, '优化版')
    orig = None
    if len(sys.argv) > 1:
        orig = run(os.path.abspath(sys.argv[1]), '原版', orig=True)
    if opt and orig:
        print('\n结论：优化版比原版快 %.2f 倍，单帧节省 %.2f ms（约 %.1f%%）' % (
            orig / opt, orig - opt, (orig - opt) / orig * 100))
    elif opt:
        print('\n（传入原版目录路径可得到直接对比：python benchmark.py <原版目录>）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
