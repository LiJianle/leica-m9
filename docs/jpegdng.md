# JPEG 系数读取与 DNG 矩阵循环

基线为 f15f942 的 mod-menu143.json。只在 BF547 原函数内改写，不另找空位。下表使用固件里的地址，右端不含在内。JPEG 两处在启动时会复制到 L1。

| 位置 | 改写区间 | 改法 |
| --- | --- | --- |
| JPEG DC 后的系数循环入口 | [0x2621a, 0x2621e)、[0x26224, 0x2622e) | 还有系数时直接到 0x26222。提前把 8 放进 R0，常用路径保留 P0，不再重复取缓冲指针。 |
| JPEG AC | [0x262aa, 0x262c2) | 直接把指针读入 P0。位数不够时才准备 R0 和 R2，仍从 0x26334 调补充函数。0x262c2、0x262c4、0x262c6 的三个防投机加载 NOP 保留。 |
| DNG 矩阵 | [0x58018, 0x5801c)、[0x58020, 0x58098) | 0 或 1 个像素仍跳过。首像素保持原处理，余下 B1−1 个用 LC1 硬件循环，乘加顺序、截断和写回顺序不变。 |

## 复现

按上游开发文档准备原厂 BF547、work/BF547.dis、Blackfin 模拟器及 binutils。在仓库根目录运行，保留 Python 断言。

```sh
python3 tools/jpegdng.py mods/m9-plus/mod-menu143.json mods/m9-plus/mod-jpegdng.json
python3 tools/deadcode.py --check
python3 tools/codecheck.py mods/m9-plus/mod-jpegdng.json
python3 tools/jpegdngtest.py mods/m9-plus/mod-menu143.json mods/m9-plus/mod-jpegdng.json
python3 tools/speed110test.py mods/m9-plus/mod-menu143.json mods/m9-plus/mod-jpegdng.json
```

入口检查除了上游两项，还用 jpegdngtest.py 比较改前、改后的反汇编、L1 目标和地址表。跨区间的直接跳入只有原有的 0x5801c → 0x58020，仍落在循环准备代码的第一条指令。五段外的 BF547 字节不变。

## 结果

- JPEG DC 后的分支 24/24，涵盖系数边界、结束标志、缓冲位数。AC 63/63，检查宽度 0–15、零游程、恰好够读及需要补充时的参数和缓冲状态。
- 整图编码用上游 speed110test.py。6 张照片各取 320×192 中心区域，每张 8 种设置，另有 126 组合成输入。174 组 JPEG 和返回值一致，0 跳过。各组编码指令数变化均为 0.0%（脚本显示精度）。两处 JPEG 修改在解码侧，编码只做回归对照。
- 回放另测一张 5216×3472 的 M9 JPEG。两版分别用同一张图片作为虚拟 FAT32 卡里唯一的 DCIM/100LEICA/L1000001.JPG，冷启动，M9_TIMER_DIV=3，M9_KEYS=key_v@10500。记录 M9_TRACE_PCS=648b4,59614,5c5b4,5d0a2。由 jpegdec_decode 入口到 gallery_on_image_loaded 入口，1,018,574,176 → 967,466,334 条（减少 5.02%）。解码缓冲从 0x1bdff00 起，36,219,904 字节全部一致。该区间含其他线程的指令。两版都经过 0x5d0a2 绘制返回点之后，再从 0x9fe400 读取 320×240 RGB 画面，230,400 字节相同。
- DNG 测试在矩阵循环前后读 CYCLES，两版带相同的测量指令。每组比较整块内存，包括第一像素、未写区域和两端保护字节，同时对照独立的 32 位乘加及限幅计算。这个测试不经过 JPEG 编码器。

| 像素数 | 原指令数 | 修改后 | 减少 |
| ---: | ---: | ---: | ---: |
| 0 | 23 | 23 | 0% |
| 1 | 23 | 23 | 0% |
| 2 | 94 | 85 | 9.57% |
| 3 | 167 | 150 | 10.18% |
| 117 | 8,489 | 7,560 | 10.94% |
| 118 | 8,562 | 7,625 | 10.94% |
| 119 | 8,635 | 7,690 | 10.94% |
| 320 | 23,308 | 20,755 | 10.95% |

百分比只表示 Blackfin 模拟器在上述区间执行的指令条数变化。没有测量相机上的耗时。
