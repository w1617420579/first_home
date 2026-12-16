# 坦克大战（可运行修复版）

由 6 个原始源文件 + 新增 `assets.py` 组成，`image/`、`music/` 为**自动生成的占位资源**（形状正确、内容简化），
用于在没有原始素材的情况下验证代码可跑通。拿到真实素材后，直接替换同名文件即可。

## 运行

```bash
pip install pygame
python main.py          # 在任意工作目录下执行都可以
```

资源定位由 `assets.py` 负责：以**脚本所在目录**为基准，兼容
`<工程>/image|music`、`<父目录>/image|music`（对应打包后的 `dist/main` + `dist/image|music`）
以及 PyInstaller 的 `sys._MEIPASS`，与当前工作目录、操作系统路径分隔符无关。

## 操作

| 玩家 | 移动 | 开火 |
|---|---|---|
| 1 | `W A S D` | `J` |
| 2 | 方向键 | 小键盘 `0` |

作弊键：`e` 升级、`q` 降级、`3` 满级、`2` 速度切换、`1` 补老家砖墙、`4` 补老家铁墙；`Ctrl+C` 退出。

## 目录

```
assets.py          统一资源定位 + 图片解码缓存
main.py            主循环、事件、绘制、碰撞与规则
myTank.py          我方坦克
enemyTank.py       敌方坦克
bulletClass.py     子弹
wall.py            砖墙/铁墙与地图
food.py            道具
image/ music/      占位资源（35 张 PNG + 7 个 WAV）
tools/
  make_assets.py   重新生成占位资源
  verify_assets.py 核验所有资源引用能定位并真实加载
  probe.py         无头(dummy 驱动)运行探针，按帧注入事件
```

## 自检

```bash
python tools/verify_assets.py                 # 35/35 资源引用命中
python tools/probe.py . 3000                  # 快速跑 3000 帧，注入按键/定时事件后退出
PROBE_REALTIME=1 python tools/probe.py . 240  # 真实 60fps 跑约 4 秒
```

## 已知未实现（保持原设计，不擅自扩展）

- 无重开、关卡推进、计分与胜负结算，结束只显示 `GAME OVER`。
- 无敌道具无视觉表现（仅逻辑生效，8 秒）。
- 玩家 2 的子弹对 3 血绿色坦克仍是一击必杀，与玩家 1 的分血逻辑不一致。
- `NOTMOVEEVENT` 为周期性触发，"敌人静止"道具的恢复时间在 0~8 秒之间，不精确。
