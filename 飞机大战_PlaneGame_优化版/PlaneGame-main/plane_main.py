# -*- coding: utf-8 -*-
"""飞机大战主程序（优化版）

相对原版的改动：
  * 帧循环内零磁盘 IO：图片 / 音效 / 字体全部走 plane_sprites 的缓存；
  * 三重 for + collide_mask → groupcollide / spritecollide，且精灵自带 mask 缓存；
  * 伤害在碰撞阶段即时结算，修掉"晚一帧扣血 / 敌机被重复撞击"；
  * 重开改为就地 reset，不再递归 new PlaneGame（原版每重开一局 BGM 叠一层、调用栈加一层）；
  * 重开分数清零、结束/暂停后停止刷敌机与开火、血条列表安全遍历；
  * 新增 P 暂停 / R 重开 / 最高分显示 / 斜向移动 / 窗口标题。
玩法数值（血量、伤害、buff 频率、动画帧数、Boss 阈值）全部保持原样。
"""
import sys
import pygame
from plane_sprites import *  # noqa: F401,F403 —— 保持与原版一致的常量/类名约定


class PlaneGame(object):
    """飞机大战主游戏"""

    best_score = 0   # 会话内最高分，重开不重置

    def __init__(self):
        print("游戏初始化")
        pygame.display.set_caption("飞机大战 / PlaneGame")
        pygame.font.init()

        self.screen = pygame.display.set_mode(SCREEN_RECT.size)
        self.canvas_over = CanvasOver(self.screen)
        self.clock = pygame.time.Clock()
        self.score = GameScore()

        # HUD / 暂停按钮资源（缓存）
        self.hud_font = get_font(28)
        self.pause_font = get_font(33)
        self.img_pause = load_image("./images/pause_nor.png")
        self.img_resume = load_image("./images/resume_nor.png")
        self.pause_rect = pygame.Rect(8, 8, *self.img_pause.get_size())

        self.music_use_bomb = load_sound("./music/use_bomb.wav")
        self.game_over = False
        self.paused = False
        self.index = 0            # Boss 出场计数

        set_score(0)
        self.__create_sprites()
        self.__set_timers()
        play_bgm("./music/game_music.ogg", 0.3)

    # ------------------------------------------------------------ 初始化
    def __set_timers(self):
        """set_timer 对同一 eventid 是覆盖语义，重开时重复调用不会叠加定时器。"""
        pygame.time.set_timer(CREATE_ENEMY_EVENT, random.randint(1000, 2000))
        pygame.time.set_timer(HERO_FIRE_EVENT, 400)
        pygame.time.set_timer(BUFF1_SHOW_UP, random.randint(10000, 20000))
        pygame.time.set_timer(BUFF2_SHOW_UP, random.randint(20000, 40000))
        pygame.time.set_timer(ENEMY_FIRE_EVENT, 2000)

    def __create_sprites(self):
        # 先停掉旧局里循环播放的 Boss 飞行音
        for group in (getattr(self, 'enemy_group', None), getattr(self, 'enemy_boom', None)):
            if group:
                for sprite in group:
                    fly = getattr(sprite, 'music_fly', None)
                    if fly is not None:
                        fly.stop()
        for name in ('back_group', 'enemy_group', 'hero_group', 'enemy_bullet_group',
                     'buff1_group', 'enemy_boom'):
            g = getattr(self, name, None)
            if g is not None:
                g.empty()
        for hero in getattr(self, 'hero_group', ()):
            hero.bullets.empty()

        self.back_group = pygame.sprite.Group(Background(), Background(True))
        self.enemy_group = pygame.sprite.Group()
        self.hero = Hero()
        self.hero_group = pygame.sprite.Group(self.hero)
        self.enemy_bullet_group = pygame.sprite.Group()
        self.bars = [self.hero.bar]
        self.buff1_group = pygame.sprite.Group()
        self.enemy_boom = pygame.sprite.Group()
        self.bombs = []               # 炸弹数目的唯一来源，取代 hero.bomb

    def __reset_game(self):
        """就地重开：不新建 PlaneGame、不递归，避免 BGM 叠加与调用栈增长。"""
        stop_bgm()
        set_score(0)
        self.game_over = False
        self.paused = False
        self.index = 0
        self.__create_sprites()
        self.__set_timers()
        play_bgm("./music/game_music.ogg", 0.3)
        pygame.event.clear()          # 丢掉结束/暂停期间积压的事件
        print("游戏重开")

    @staticmethod
    def __quit():
        pygame.quit()
        sys.exit()

    @staticmethod
    def __start__():
        """兼容原入口写法，只创建一次实例。"""
        PlaneGame().start_game()

    # ------------------------------------------------------------ 主循环
    def start_game(self):
        print("游戏开始...")
        while True:
            self.clock.tick(FRAME_PER_SEC)
            self.__event_handler()

            if self.game_over:
                self.canvas_over.update(best=PlaneGame.best_score)
            elif self.paused:
                self.__draw_pause()
            else:
                self.__check_collide()
                self.__update_sprites()
                if self.game_over:
                    self.canvas_over.update(best=PlaneGame.best_score)

            pygame.display.update()

    # ------------------------------------------------------------ 事件
    def __event_handler(self):
        # Boss 出场判定（游戏中才生效）
        if not self.game_over and not self.paused:
            if self.score.getvalue() > 200 + 500 * self.index:
                self.boss = Boss()
                self.enemy_group.add(self.boss)
                self.bars.append(self.boss.bar)
                self.index += 1

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.__quit()
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_p:
                self.__toggle_pause()
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_r and self.game_over:
                self.__reset_game()
                return
            elif self.game_over:
                flag = self.canvas_over.event_handler(event)
                if flag == 1:
                    self.__reset_game()
                    return
                if flag == 0:
                    self.__quit()
            elif self.paused:
                if event.type == pygame.MOUSEBUTTONDOWN and self.pause_rect.collidepoint(event.pos):
                    self.__toggle_pause()
                # 暂停期间定时器事件直接丢弃，恢复时不会积压爆发
            else:
                self.__game_event(event)

        keys = pygame.key.get_pressed()
        if self.game_over or self.paused:
            self.heros_move(0, 0)
            return
        # x / y 独立判定：支持斜向移动（原版 elif 链一次只认一个方向）
        self.heros_move((keys[pygame.K_RIGHT] - keys[pygame.K_LEFT]) * 5,
                        (keys[pygame.K_DOWN] - keys[pygame.K_UP]) * 5)

    def __game_event(self, event):
        """正常游戏状态下的事件分派。"""
        if event.type == CREATE_ENEMY_EVENT:
            if self.score.getvalue() < 20:
                enemy = Enemy()
            elif random.randint(0, 100) % 4:
                enemy = Enemy()
            else:
                enemy = Enemy(2)
            self.enemy_group.add(enemy)
            self.bars.append(enemy.bar)
            # 每次刷怪后重掷间隔：原版 set_timer 只在开局随机一次，之后节奏
            # 完全机械；这里让节奏随机且随分数温和加快（README 可增添需求 6）
            base = max(900, 1800 - int(self.score.getvalue() * 0.2))
            pygame.time.set_timer(CREATE_ENEMY_EVENT, random.randint(base // 2, base))
        elif event.type == HERO_FIRE_EVENT:
            for hero in self.hero_group:
                hero.fire()
        elif event.type == BUFF1_SHOW_UP:
            self.buff1_group.add(Buff1())
        elif event.type == BUFF2_SHOW_UP:
            buff = Buff3() if self.hero.bar.color == color_red else Buff2()
            self.buff1_group.add(buff)
        elif event.type == ENEMY_FIRE_EVENT:
            for enemy in list(self.enemy_group):
                if enemy.number >= 2:
                    # 只同步本次新建的子弹，不再反复 add 历史子弹
                    self.enemy_bullet_group.add(*enemy.fire())
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_SPACE:
            self.bomb_throw()
        elif event.type == pygame.MOUSEBUTTONDOWN and self.pause_rect.collidepoint(event.pos):
            self.__toggle_pause()

    def heros_move(self, x=0, y=0):
        self.hero.speedx = x
        self.hero.speedy = y

    def bomb_throw(self):
        if not self.bombs:
            return
        self.music_use_bomb.play()
        self.bombs.pop()
        for enemy in list(self.enemy_group):
            # 普通敌机直接满血抹掉；Boss 掉 20 点（与原版一致）
            self.__damage(enemy, enemy.bar.value if enemy.number < 3 else 20)

    # ------------------------------------------------------------ 碰撞
    def __damage(self, target, amount):
        """即时结算伤害：扣血 → 置爆炸标志 → 敌机死亡时移入爆炸组。

        原版在碰撞处只置 isboom，真正扣血发生在下一帧的 Enemy.update，
        于是"判断死亡"永远晚一帧，爆炸中的敌机还会被其它子弹重复命中。
        """
        target.bar.length -= target.bar.weight * amount
        target.isboom = True
        if target.bar.length <= 0 and getattr(target, 'number', 0) != 0 \
                and target in self.enemy_group:
            self.enemy_group.remove(target)
            self.enemy_boom.add(target)

    def __check_collide(self):
        # 1. 英雄子弹摧毁敌机：一次 groupcollide 取代原来的三重循环
        for hero in list(self.hero_group):
            hits = pygame.sprite.groupcollide(
                hero.bullets, self.enemy_group, True, False,
                pygame.sprite.collide_mask)
            for bullet, enemies in hits.items():
                for enemy in enemies:
                    self.__damage(enemy, bullet.hity)

        # 2. 敌机撞毁英雄
        for enemy in pygame.sprite.spritecollide(
                self.hero, self.enemy_group, False, pygame.sprite.collide_mask):
            if enemy.number < 3:
                enemy.bar.length = 0
                enemy.isboom = True
                self.enemy_group.remove(enemy)
                self.enemy_boom.add(enemy)
                self.__damage(self.hero, self.hero.bar.value / 4)
                if self.hero.buff1_num > 0:
                    self.hero.buff1_num -= 1
                    self.hero.music_degrade.play()
            else:
                self.hero.bar.length = 0
                self.hero.isboom = True

        # 3. 敌军子弹摧毁英雄
        for _ in pygame.sprite.spritecollide(
                self.hero, self.enemy_bullet_group, True, pygame.sprite.collide_mask):
            self.__damage(self.hero, 1)
            if self.hero.buff1_num > 0:
                self.hero.music_degrade.play()
                if self.hero.buff1_num == 5:
                    for mate in (getattr(self, 'mate1', None), getattr(self, 'mate2', None)):
                        if mate is not None:
                            mate.kill()
                self.hero.buff1_num -= 1

        if not self.hero.alive():
            self.hero.rect.right = -10
            if self.hero.buff1_num == 5:
                for mate in (getattr(self, 'mate1', None), getattr(self, 'mate2', None)):
                    if mate is not None:
                        mate.rect.right = -10
            self.game_over = True
            return

        # 4. 吸收 buff
        for buff in pygame.sprite.spritecollide(
                self.hero, self.buff1_group, False, pygame.sprite.collide_mask):
            buff.music_get.play()
            if buff.speedy == 1:
                if self.hero.buff1_num < 6:
                    self.hero.buff1_num += 1
                    self.hero.music_upgrade.play()
                    if self.hero.buff1_num == 5:
                        self.team_show()
            elif buff.speedy == 2:
                self.bombs.append(load_image("./images/bomb.png"))
            elif buff.speedy == 3:
                if self.hero.bar.length < self.hero.bar.weight * self.hero.bar.value:
                    self.hero.bar.length += self.hero.bar.weight * self.hero.bar.value
            buff.kill()

    def team_show(self):
        self.mate1 = Heromate(-1)
        self.mate2 = Heromate(1)
        self.hero_group.add(self.mate1, self.mate2)

    # ------------------------------------------------------------ 更新 / 绘制
    def __update_sprites(self):
        self.back_group.update()
        self.back_group.draw(self.screen)

        self.enemy_group.update()
        self.enemy_group.draw(self.screen)

        self.enemy_boom.update()
        self.enemy_boom.draw(self.screen)

        self.heros_update()
        self.hero_group.draw(self.screen)

        for hero in self.hero_group:
            hero.bullets.update()
            hero.bullets.draw(self.screen)

        self.buff1_group.update()
        self.buff1_group.draw(self.screen)

        self.bars_update()
        self.bombs_update()

        self.enemy_bullet_group.update()
        self.enemy_bullet_group.draw(self.screen)

        self.score_show()
        self.screen.blit(self.img_pause, self.pause_rect)

    def heros_update(self):
        for hero in self.hero_group:
            if hero.number == 1:
                hero.rect.bottom = self.hero.rect.bottom
                hero.rect.left = self.hero.rect.right
            elif hero.number == -1:
                hero.rect.bottom = self.hero.rect.bottom
                hero.rect.right = self.hero.rect.left
            hero.update()

    def bars_update(self):
        # 原版在 for 循环里 self.bars.remove(bar)，会跳过后续元素
        alive = []
        for bar in self.bars:
            if bar.length > 0:
                bar.update(self.screen)
                alive.append(bar)
        self.bars = alive

    def bombs_update(self):
        for i, bomb in enumerate(self.bombs, 1):
            self.screen.blit(bomb, (0, 700 - bomb.get_rect().height * i))

    def score_show(self):
        PlaneGame.best_score = max(PlaneGame.best_score, int(self.score.getvalue()))
        image = self.hud_font.render("SCORE:%d" % int(self.score.getvalue()),
                                    True, color_gray)
        rect = image.get_rect()
        rect.bottom, rect.right = 700, 480
        self.screen.blit(image, rect)
        if PlaneGame.best_score > 0:
            best = self.hud_font.render("BEST:%d" % PlaneGame.best_score,
                                       True, color_gray)
            br = best.get_rect()
            br.top, br.right = 8, SCREEN_RECT.right - 8
            self.screen.blit(best, br)

    def __toggle_pause(self):
        if self.game_over:
            return
        self.paused = not self.paused
        self.heros_move(0, 0)

    def __draw_pause(self):
        self.screen.blit(self.img_resume, self.pause_rect)
        text = self.pause_font.render("PAUSED  (P / click to resume)",
                                      True, color_gray)
        r = text.get_rect()
        r.center = self.screen.get_rect().center
        self.screen.blit(text, r)


if __name__ == '__main__':
    PlaneGame.__start__()
