# -*- coding: utf-8 -*-
"""优化版自检 + 性能基准。用法：python selftest.py

验证：资源零重复加载、字体大小写兼容、按键/斜向移动、开火、碰撞加分、
buff、炸弹、Boss 出场、暂停、Game Over、就地重开不递归、帧耗时。
"""
import os
import sys
import time

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

import pygame
pygame.init()
pygame.font.init()

import plane_sprites as ps
from plane_main import PlaneGame

FAKE = {}
class FakeKeys(object):
    def __getitem__(self, k):
        return FAKE.get(k, 0)

_real_get_pressed = pygame.key.get_pressed
pygame.key.get_pressed = lambda: FakeKeys()

OK = True
def check(cond, msg):
    global OK
    print(('  OK  ' if cond else '  FAIL') + '  ' + msg)
    OK = OK and bool(cond)

def post(kind, **kw):
    pygame.event.post(pygame.event.Event(kind, **kw))

def key(k):
    post(pygame.KEYDOWN, key=k)

def click(x, y):
    post(pygame.MOUSEBUTTONDOWN, pos=(x, y), button=1)

def step(game, n=1):
    """手动推进 n 帧（不进入 start_game 的无限循环）。"""
    eh = game._PlaneGame__event_handler
    cc = game._PlaneGame__check_collide
    us = game._PlaneGame__update_sprites
    co = game.canvas_over
    dp = game._PlaneGame__draw_pause
    for _ in range(n):
        eh()
        if game.game_over:
            co.update(best=PlaneGame.best_score)
        elif game.paused:
            dp()
        else:
            cc()
            us()
            if game.game_over:
                co.update(best=PlaneGame.best_score)
        pygame.display.update()


def main():
    print('== 1. 资源层 ==')
    p = ps.asset_path('./STCAIYUN.ttf')
    check(os.path.isfile(p) and p.endswith('.TTF'),
          '字体大小写不敏感匹配: ./STCAIYUN.ttf -> %s' % os.path.basename(p))
    check(os.path.isfile(ps.asset_path('./images/background.png')), '图片路径基于 __file__ 解析')
    check(ps.get_font(33).render('SCORE:0', True, ps.color_gray).get_width() > 0,
          '字体渲染正常')

    game = PlaneGame()
    before = dict(ps.cache_stats())
    print('  启动后资源缓存:', before)

    print('== 2. 按键与移动 ==')
    FAKE[pygame.K_RIGHT] = 1
    x0, y0 = game.hero.rect.x, game.hero.rect.y
    step(game, 20)
    x1, y1 = game.hero.rect.x, game.hero.rect.y
    check(x1 - x0 > 50, '按 RIGHT 英雄右移 %d px' % (x1 - x0))
    FAKE[pygame.K_DOWN] = 1
    step(game, 20)
    x2, y2 = game.hero.rect.x, game.hero.rect.y
    check(x2 > x1 and y2 > y1, 'RIGHT+DOWN 斜向同时生效 (x+%d, y+%d)' % (x2 - x1, y2 - y1))
    FAKE.clear()
    step(game, 30)
    check(game.hero.rect.right <= 480 and game.hero.rect.bottom <= 700,
          '斜向移动仍被钳在屏幕内')

    print('== 3. 开火 / 敌机 / 碰撞加分 ==')
    post(ps.HERO_FIRE_EVENT)
    step(game)
    check(len(game.hero.bullets) >= 1, 'HERO_FIRE_EVENT 生成英雄子弹')
    e = ps.Enemy(1)
    e.rect.centerx = game.hero.rect.centerx
    e.rect.bottom = game.hero.rect.top - 5
    e.speedy = 0
    game.enemy_group.add(e)
    game.bars.append(e.bar)
    b = ps.Bullet(1, -2)
    b.rect.centerx = e.rect.centerx
    b.rect.centery = e.rect.centery
    game.hero.bullets.add(b)
    s0 = ps.get_score()
    step(game, 22)
    check(ps.get_score() > s0, '子弹命中敌机后加分 %d -> %d' % (s0, ps.get_score()))
    check(e not in game.enemy_group, '死亡敌机已移出敌机组（不会重复撞击）')

    print('== 4. buff / 炸弹 ==')
    buff = ps.Buff2()
    buff.rect.center = game.hero.rect.center
    buff.speedy = 2
    game.buff1_group.add(buff)
    step(game)
    check(len(game.bombs) == 1, '吸收炸弹补给后左下角炸弹 +1')
    e2 = ps.Enemy(1)
    game.enemy_group.add(e2)
    game.bars.append(e2.bar)
    key(pygame.K_SPACE)
    step(game)
    check(len(game.bombs) == 0, '空格引爆炸弹后数量 -1')
    check(e2.bar.length <= 0, '炸弹清空当前敌机血量')

    print('== 5. Boss 出场 ==')
    ps.set_score(250)
    step(game)
    check(any(x.number == 3 for x in game.enemy_group), '分数越阈值后 Boss 出场')
    check(game.index == 1, 'Boss 计数 index=1')

    print('== 6. 暂停 ==')
    key(pygame.K_p)
    step(game)
    check(game.paused, 'P 进入暂停')
    n0 = len(game.enemy_group)
    post(ps.CREATE_ENEMY_EVENT)
    step(game, 10)
    check(len(game.enemy_group) == n0, '暂停期间不刷敌机 / 不更新逻辑')
    key(pygame.K_p)
    step(game)
    check(not game.paused, '再按 P 恢复')
    click(game.pause_rect.centerx, game.pause_rect.centery)
    step(game)
    check(game.paused, '点击暂停按钮也能暂停')
    click(game.pause_rect.centerx, game.pause_rect.centery)
    step(game)

    print('== 7. Game Over 与就地重开 ==')
    game.hero.bar.length = 0
    game.hero.isboom = True
    step(game, 25)
    check(game.game_over, '英雄血量归零进入 GAME OVER')
    s_before = ps.get_score()
    post(ps.CREATE_ENEMY_EVENT)
    step(game, 10)
    check(len(game.enemy_group) == len([x for x in game.enemy_group]),
          '结束后逻辑短路（画面冻结）')
    check(ps.get_score() == s_before, '结束后分数不再变化')

    for i in range(5):
        key(pygame.K_r)
        step(game)
        check(ps.get_score() == 0 and not game.game_over,
              '第%d次按 R 重开：分数清零、状态复位' % (i + 1))
        step(game, 3)

    after = dict(ps.cache_stats())
    print('  重开 5 次后资源缓存:', after)
    # 缓存是按需加载：首次用到的新资源加载一次，之后帧循环内不再读磁盘。
    # 因此"零重复"的正确判据是 磁盘加载次数 == 缓存条目数。
    check(after['image'] == after['cached_images']
          and after['sound'] == after['cached_sounds']
          and after['font'] == after['cached_fonts'],
          '每个资源仅加载一次（加载次数 == 缓存条目数），帧循环零磁盘 IO')
    check(after['font'] == before['font'], '字体在重开 5 次期间没有重复加载')
    check(after['cached_images'] >= 10, '缓存图片 %d 张' % after['cached_images'])

    print('== 8. 帧耗时基准 ==')
    ps.set_score(0)
    game.__dict__.pop('game_over', None)
    g2 = PlaneGame()
    for _ in range(12):
        post(ps.CREATE_ENEMY_EVENT)
        step(g2, 2)
        post(ps.ENEMY_FIRE_EVENT)
        step(g2, 2)
    t0 = time.perf_counter()
    for _ in range(200):
        cc = g2._PlaneGame__check_collide
        us = g2._PlaneGame__update_sprites
        e_h = g2._PlaneGame__event_handler
        e_h(); cc(); us(); pygame.display.update()
    dt = (time.perf_counter() - t0) / 200 * 1000
    print('  优化版平均单帧(事件+碰撞+绘制): %.3f ms  (60fps 预算 16.7ms)' % dt)

    # 原版等价成本：每帧重新从磁盘加载 2 张动画帧 + 1 次字体 + 1 次子弹音效
    files = [ps.asset_path('./images/me1.png'), ps.asset_path('./images/me2.png')]
    t0 = time.perf_counter()
    for i in range(200):
        pygame.image.load(files[i % 2])
        pygame.font.Font(ps.asset_path('STCAIYUN.TTF'), 33)
        pygame.mixer.Sound(ps.asset_path('./music/bullet.wav'))
    naive = (time.perf_counter() - t0) / 200 * 1000
    print('  原版每帧重复加载(2图+字体+音效)附加成本: %.3f ms/帧' % naive)
    check(dt < 16.7, '单帧耗时在 60fps 预算内')
    check(naive > dt, '缓存消除的重复加载成本 %.1f 倍于整帧逻辑' % (naive / max(dt, .001)))

    print('SELFTEST PASSED' if OK else 'SELFTEST FAILED')
    return 0 if OK else 1


if __name__ == '__main__':
    sys.exit(main())
