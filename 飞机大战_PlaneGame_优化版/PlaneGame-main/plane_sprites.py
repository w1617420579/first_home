# -*- coding: utf-8 -*-
"""飞机大战：精灵、资源层与全局状态（优化版）

相对原版（2019.8.12）的改动：
  1. 新增统一资源缓存：图片 / 音效 / 字体只加载一次，帧循环内不再读磁盘；
  2. asset_path() 基于 __file__ 解析路径，并做大小写不敏感匹配
     （原版写 './STCAIYUN.ttf'，实际文件是 'STCAIYUN.TTF'，在 Linux / 打包环境会直接崩）；
  3. 所有精灵缓存 mask，配合 collide_mask 不再每帧从 surface 重算；
  4. 分数改为 set_score / add_score 接口，重开一局可真正清零；
  5. 音效缺失或 mixer 不可用时降级为静音对象，游戏不中断；
  6. 血条、动画游标、开火分支的若干等价化简。

类名、常量名、玩法数值全部保持与原版一致，便于对照原 README 中的教程源码。
"""
import os
import random
import pygame

pygame.init()

# ---------------------------------------------------------------- 常量
SCORE = 0
SCREEN_RECT = pygame.Rect(0, 0, 480, 700)
color_blue = (30, 144, 255)
color_green = (0, 255, 0)
color_red = (255, 0, 0)
color_purple = (148, 0, 211)
color_gray = (251, 255, 242)

FRAME_PER_SEC = 60
CREATE_ENEMY_EVENT = pygame.USEREVENT
HERO_FIRE_EVENT = pygame.USEREVENT + 1
BUFF1_SHOW_UP = pygame.USEREVENT + 2
BUFF2_SHOW_UP = pygame.USEREVENT + 3
ENEMY_FIRE_EVENT = pygame.USEREVENT + 4
BOMB_THROW = pygame.USEREVENT + 5

# ---------------------------------------------------------------- 资源层
_ROOT = os.path.dirname(os.path.abspath(__file__))
_IMAGES = {}
_SOUNDS = {}
_FONTS = {}
_STATS = {'image': 0, 'sound': 0, 'font': 0}


def cache_stats():
    """返回真实磁盘加载次数与缓存条目数，供自检 / 性能对比使用。"""
    return dict(_STATS, cached_images=len(_IMAGES), cached_sounds=len(_SOUNDS),
                cached_fonts=len(_FONTS))


def asset_path(rel):
    """把 './images/xxx.png' 之类的相对路径解析为绝对路径。

    逐段做大小写不敏感匹配：Windows 下大小写不敏感，Linux / macOS / PyInstaller
    打包后敏感，原版正是栽在 'STCAIYUN.ttf' 与 'STCAIYUN.TTF' 这一个字母上。
    """
    parts = [p for p in str(rel).replace('\\', '/').split('/') if p not in ('', '.')]
    cur = _ROOT
    for part in parts:
        direct = os.path.join(cur, part)
        if os.path.exists(direct):
            cur = direct
            continue
        try:
            names = os.listdir(cur)
        except OSError:
            return direct
        match = next((n for n in names if n.lower() == part.lower()), None)
        if match is None:
            return direct          # 交给调用方抛出可读的缺失错误
        cur = os.path.join(cur, match)
    return cur


class _SilentSound(object):
    """音频不可用时的空实现，保证 play/stop/set_volume 调用点无需到处判空。"""
    def play(self, *a, **kw): pass
    def stop(self): pass
    def set_volume(self, *a): pass
    def get_length(self): return 0.0


SILENT = _SilentSound()


def load_image(rel):
    key = asset_path(rel)
    if key not in _IMAGES:
        _IMAGES[key] = pygame.image.load(key).convert_alpha()
        _STATS['image'] += 1
    return _IMAGES[key]


def load_sound(rel, volume=None):
    key = asset_path(rel)
    if key not in _SOUNDS:
        _STATS['sound'] += 1
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            snd = pygame.mixer.Sound(key)
            if volume is not None:
                snd.set_volume(volume)
            _SOUNDS[key] = snd
        except (pygame.error, FileNotFoundError, OSError):
            _SOUNDS[key] = SILENT
    return _SOUNDS[key]


def play_bgm(rel, volume=0.3):
    """BGM 走 mixer.music 流式通道，不再用 Sound 整段解码进内存。

    原版 pygame.mixer.Sound('game_music.ogg') 会把 49 秒音频整段解码
    （44.1kHz/16bit/立体声约 8.7MB）常驻内存；music 通道按缓冲流式播放。
    """
    try:
        if not pygame.mixer.get_init():
            pygame.mixer.init()
        pygame.mixer.music.load(asset_path(rel))
        pygame.mixer.music.set_volume(volume)
        pygame.mixer.music.play(-1)
    except (pygame.error, OSError, FileNotFoundError):
        pass          # 无音频设备时静音继续，游戏不中断


def stop_bgm():
    try:
        pygame.mixer.music.stop()
    except pygame.error:
        pass


def get_font(size):
    """字体只加载一次；找不到项目字体时退回 Windows 字体，再退回 pygame 内置字体。"""
    if size not in _FONTS:
        _STATS['font'] += 1
        pygame.font.init()
        candidates = [asset_path('STCAIYUN.TTF')]
        win_dir = os.environ.get('WINDIR') or os.environ.get('SystemRoot') or r'C:\Windows'
        candidates += [os.path.join(win_dir, 'Fonts', n) for n in
                       ('msyh.ttc', 'msyhbd.ttc', 'simhei.ttf', 'simsun.ttc', 'arial.ttf')]
        for path in candidates:
            if os.path.isfile(path):
                try:
                    _FONTS[size] = pygame.font.Font(path, size)
                    break
                except (pygame.error, OSError):
                    continue
        if size not in _FONTS:
            _FONTS[size] = pygame.font.Font(None, size)  # 不查系统字体表，兜底必成
    return _FONTS[size]


# ---------------------------------------------------------------- 分数
def set_score(value):
    global SCORE
    SCORE = int(value)


def add_score(value):
    global SCORE
    SCORE += value


def get_score():
    return SCORE


class GameScore(object):
    """保留原接口；分数源改为模块函数，重开一局可 set_score(0)。"""
    def getvalue(self):
        return get_score()


# ---------------------------------------------------------------- 精灵基类
class GameSprite(pygame.sprite.Sprite):
    """飞机大战游戏精灵"""

    def __init__(self, image_name, speedy=1, speedx=0):
        super().__init__()
        self.set_image(image_name)
        self.rect = self.image.get_rect()
        self.speedy = speedy
        self.speedx = speedx
        self.injury = 1
        self.index = 0
        self.bar = bloodline(color_blue, self.rect.x, self.rect.y - 10, self.rect.width)

    def set_image(self, image_name):
        """换帧时同步重建 mask，供 collide_mask 直接使用（避免每帧从 surface 重算）。"""
        self.image = load_image(image_name)
        self.mask = pygame.mask.from_surface(self.image)

    def update(self):
        self.rect.y += self.speedy
        self.rect.x += self.speedx
        self.bar.x = self.rect.x
        self.bar.y = self.rect.y - 10


class Background(GameSprite):
    """游戏背景精灵（两张 480x700 交替滚动）"""

    def __init__(self, is_alt=False):
        super().__init__("./images/background.png")
        if is_alt:
            self.rect.y = -self.rect.height

    def update(self):
        super().update()
        if self.rect.y >= SCREEN_RECT.height:
            self.rect.y = -self.rect.height


class Boss(GameSprite):
    def __init__(self):
        super().__init__("./images/enemy3_n1.png", 0, 1)
        self.music_boom = load_sound("./music/enemy3_down.wav")
        self.music_fly = load_sound("./music/enemy3_flying.wav")
        self.music_fly.play(-1)
        self.rect.centerx = 240
        self.isboom = False
        self.number = 3
        self.index1 = 1
        self.index2 = 0
        self.index3 = 0
        self.index4 = 0
        self.injury = 1
        self.bar = bloodline(color_purple, 0, 0, 480, 8, 200)
        self.bullets = pygame.sprite.Group()

    def fire(self):
        """返回本次新建的子弹，供主程序加入全局敌军子弹组。"""
        new = []
        for j in range(2, 7):
            bullet = Bullet(0, 1)
            bullet.injury = 1
            bullet.rect.centerx = self.rect.centerx
            bullet.rect.y = self.rect.bottom
            bullet.speedx = 0 if j == 2 else (-1) ** j * ((j - 1) // 2)
            self.bullets.add(bullet)
            new.append(bullet)
        return new

    def update(self):
        # 左右移动
        if self.index4 % 2 == 0:
            if self.index3 % 50 == 0 and (self.index3 // 50) % 2 == 1:
                self.speedx = -self.speedx
            self.rect.x += self.speedx
            self.index3 += 1
        self.index4 += 1

        # 飞行动画
        self.set_image("./images/enemy3_n%d.png" % ((self.index1 // 6) % 2 + 1))
        self.index1 += 1

        # 爆炸动画（伤害已在碰撞阶段即时结算，这里只播放动画）
        if self.isboom:
            if self.bar.length <= 0:
                self.music_fly.stop()
                if self.index2 == 0:
                    self.music_boom.play()
                if self.index2 < 29:
                    self.set_image("./images/enemy3_down%d.png" % (self.index2 // 7))
                    self.index2 += 1
                else:
                    self.kill()
                    add_score(self.bar.value)
            else:
                self.isboom = False


class Enemy(GameSprite):
    """敌机精灵"""

    def __init__(self, num=1):
        self.number = num
        super().__init__("./images/enemy%d.png" % num)
        self.music_boom = load_sound(
            "./music/enemy1_down.wav" if num == 1 else "./music/enemy2_down.wav")
        self.speedy = random.randint(1, 3)
        self.rect.bottom = 0
        self.rect.x = random.randint(0, SCREEN_RECT.width - self.rect.width)
        self.isboom = False
        self.index = 0
        if self.number == 1:
            self.bar = bloodline(color_blue, self.rect.x, self.rect.y, self.rect.width)
        else:
            self.bar = bloodline(color_blue, self.rect.x, self.rect.y,
                                 self.rect.width, 3, 4)
        self.bullets = pygame.sprite.Group()

    def fire(self):
        new = []
        for i in range(0, 2):
            bullet = Bullet(0, random.randint(self.speedy + 1, self.speedy + 3))
            bullet.rect.bottom = self.rect.bottom + i * 20
            bullet.rect.centerx = self.rect.centerx
            self.bullets.add(bullet)
            new.append(bullet)
        return new

    def update(self):
        super().update()
        if self.rect.y > SCREEN_RECT.height:
            self.kill()
            self.bar.length = 0
            return
        if self.isboom:
            if self.bar.length <= 0:
                if self.index == 0:
                    self.music_boom.play()
                if self.index < 17:
                    self.set_image("./images/enemy%d_down%d.png" %
                                   (self.number, self.index // 4))
                    self.index += 1
                else:
                    self.kill()
                    add_score(self.bar.value)
            else:
                self.isboom = False


class Hero(GameSprite):
    """英雄精灵"""

    def __init__(self):
        super().__init__("./images/me1.png")
        self.music_down = load_sound("./music/me_down.wav")
        self.music_upgrade = load_sound("./music/upgrade.wav")
        self.music_degrade = load_sound("./music/supply.wav")
        self.number = 0
        self.rect.centerx = SCREEN_RECT.centerx
        self.rect.bottom = SCREEN_RECT.bottom - 120
        self.bullets = pygame.sprite.Group()
        self.isboom = False
        self.index1 = 1
        self.index2 = 0
        self.buff1_num = 0
        self.bar = bloodline(color_green, 0, 700, 480, 8, 10)

    def update(self):
        self.rect.y += self.speedy
        self.rect.x += self.speedx
        # 原版这一串用 elif，x 与 y 的边界判定互斥；斜向移动时只钳一个轴
        if self.rect.x < 0:
            self.rect.x = 0
        if self.rect.right > SCREEN_RECT.right:
            self.rect.right = SCREEN_RECT.right
        if self.rect.y < 0:
            self.rect.y = 0
        if self.rect.bottom > SCREEN_RECT.bottom:
            self.rect.bottom = SCREEN_RECT.bottom

        self.set_image("./images/me%d.png" % ((self.index1 // 6) % 2 + 1))
        self.index1 += 1

        if self.isboom:
            if self.bar.length <= 0:
                if self.index2 == 0:
                    self.music_down.play()
                if self.index2 < 17:
                    self.set_image("./images/me_destroy_%d.png" % (self.index2 // 4))
                    self.index2 += 1
                else:
                    self.kill()
            else:
                self.isboom = False

    def fire(self):
        """按 buff 等级生成弹幕，数值与排布和原版一致。"""
        if self.buff1_num == 0:
            bullet = Bullet()
            bullet.rect.bottom = self.rect.y
            bullet.rect.centerx = self.rect.centerx
            self.bullets.add(bullet)
        elif self.buff1_num <= 3:
            for i in (0, 1):
                for j in range(2, self.buff1_num + 3):
                    bullet = Bullet(2, -3)
                    bullet.rect.bottom = self.rect.y - i * 20
                    if self.buff1_num % 2 == 1:
                        bullet.rect.centerx = self.rect.centerx + (-1) ** j * 15 * (j // 2)
                    elif j == 2:
                        bullet.rect.centerx = self.rect.centerx
                    else:
                        bullet.rect.centerx = self.rect.centerx + (-1) ** j * 15 * ((j - 1) // 2)
                    self.bullets.add(bullet)
        else:  # buff1_num >= 4：三路散射，原版这里有个只跑一次的无效循环
            for j in range(2, 5):
                bullet = Bullet(3, -3)
                bullet.injury = 2
                bullet.rect.bottom = self.rect.y
                if j == 2:
                    bullet.rect.centerx = self.rect.centerx
                else:
                    bullet.rect.centerx = self.rect.centerx + (-1) ** j * 30
                    bullet.speedx = (-1) ** j
                self.bullets.add(bullet)


class Heromate(Hero):
    def __init__(self, num):
        super().__init__()
        self.set_image("./images/life.png")
        self.rect = self.image.get_rect()
        self.number = num

    def update(self):
        if self.rect.right > SCREEN_RECT.right:
            self.rect.right = SCREEN_RECT.right
        if self.rect.x < 0:
            self.rect.x = 0
        if self.rect.y < 0:
            self.rect.y = 0
        if self.rect.bottom > SCREEN_RECT.bottom:
            self.rect.bottom = SCREEN_RECT.bottom

    def fire(self):
        bullet = Bullet()
        bullet.rect.bottom = self.rect.y
        bullet.rect.centerx = self.rect.centerx
        self.bullets.add(bullet)


class Bullet(GameSprite):
    """子弹精灵：音效从缓存取，不再每颗子弹读一次 wav。"""

    def __init__(self, color=1, speedy=-2, speedx=0):
        self.hity = color
        self.music_shoot = load_sound("./music/bullet.wav", 0.4)
        if color > 0:
            self.music_shoot.play()
        super().__init__("./images/bullet%d.png" % color, speedy, speedx)

    def update(self):
        super().update()
        if self.rect.bottom < 0 or self.rect.y > SCREEN_RECT.height:
            self.kill()


class Buff1(GameSprite):
    def __init__(self):
        super().__init__("./images/bullet_supply.png", 1)
        self.music_get = load_sound("./music/get_bullet.wav")
        self.rect.bottom = 0
        self.rect.x = random.randint(0, SCREEN_RECT.width - self.rect.width)

    def update(self):
        super().update()
        if self.rect.bottom < 0:
            self.kill()


class Buff2(GameSprite):
    def __init__(self):
        super().__init__("./images/bomb_supply.png", 2)
        self.music_get = load_sound("./music/get_bomb.wav")
        self.rect.bottom = random.randint(0, SCREEN_RECT.height)
        self.rect.x = random.randint(0, SCREEN_RECT.width - self.rect.width)
        self.ran = random.randint(60, 180)

    def update(self):
        super().update()
        if self.rect.bottom < 0 or self.index == self.ran:
            self.kill()
        self.index += 1


class Buff3(Buff2):
    def __init__(self):
        super().__init__()
        self.set_image("./images/buff3.png")
        self.speedy = 3


class bloodline(object):
    def __init__(self, color, x, y, length, width=2, value=2):
        self.color = color
        self.x = x
        self.y = y
        self.length = length
        self.width = width
        self.value = value * 1.0
        self.weight = length / value
        self.color_init = color

    def update(self, canvas):
        self.color = color_red if self.length <= self.value * self.weight / 2 else self.color_init
        pygame.draw.line(canvas, self.color, (self.x, self.y),
                         (self.x + self.length, self.y), self.width)


class CanvasOver(object):
    """结束界面：图片与字体都在构造时缓存，不再每帧 pygame.font.Font()。"""
    def __init__(self, screen):
        self.img_again = load_image("./images/again.png")
        self.img_over = load_image("./images/gameover.png")
        self.font = get_font(50)
        self.rect_again = self.img_again.get_rect()
        self.rect_over = self.img_over.get_rect()
        self.rect_again.centerx = self.rect_over.centerx = SCREEN_RECT.centerx
        self.rect_again.bottom = SCREEN_RECT.centery
        self.rect_over.y = self.rect_again.bottom + 20
        self.screen = screen

    @property
    def pause_rect(self):
        return self.rect_again

    def event_handler(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN:
            pos = pygame.mouse.get_pos()
            if self.rect_again.collidepoint(pos):
                return 1
            if self.rect_over.collidepoint(pos):
                return 0
        return None

    def update(self, best=0):
        self.screen.blit(self.img_again, self.rect_again)
        self.screen.blit(self.img_over, self.rect_over)
        image = self.font.render("SCORE:%d" % int(get_score()), True, color_gray)
        rect = image.get_rect()
        rect.centerx, rect.bottom = SCREEN_RECT.centerx, self.rect_again.top - 20
        self.screen.blit(image, rect)
        if best > 0:
            b = get_font(28).render("BEST:%d" % int(best), True, color_gray)
            br = b.get_rect()
            br.centerx, br.top = SCREEN_RECT.centerx, self.rect_over.bottom + 16
            self.screen.blit(b, br)
