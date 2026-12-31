# 开发说明：Leica M9 固件改造工具

给想自己改固件的人看的技术文档。普通用户看 [README](../README.md) 就够了。

在官方固件 `m9-1_216.upd` 的基础上做修改，生成相机能接受的升级文件。所有结论都来自对固件的逆向，地址都基于 1.216。

## 目录

| 路径 | 内容 |
|---|---|
| `tools/m9fw.py` | 主工具：校验、拆包、打包、对比 |
| `tools/bfdis.sh` | 反汇编 Blackfin 代码段（需要 `brew install binutils`） |
| `previewer/index.html` | UI 预览器：用固件自带的字体、文字、图片和菜单表渲染 320×240 屏幕，可以直接改字并导出 `mod.json`。菜单的项目、顺序、选项读自固件；位置、字号、颜色还是近似值 |
| `emu/` | 模拟器：GDB 自带的 Blackfin 模拟器运行 BF547 主程序，`python3 emu/live.py` 在浏览器里操作（按键、拨轮、主开关、快门速度盘、快门、镜头、电量、SD 卡）。源码和编译产物不进版本库 |
| `mods/` | 修改定义（`mod.json`），每个子目录是一个改版，见 [mods/README.md](../mods/README.md) |
| `tools/` 其他脚本 | 每一步的补丁、模拟器单元测试、逆向和预览工具，见 [tools/README.md](../tools/README.md) |
| `firmware/stock/` | 原厂固件（徕卡版权，不进仓库，从徕卡官网下载 1.216 放到这里） |
| `work/`、`build/` | 拆包结果、反汇编、生成的固件（可随时重新生成） |

## 文档

| 文档 | 内容 |
|---|---|
| [safety-checklist.md](safety-checklist.md) | **改固件前先读**：检查清单、每版必跑的测试、出问题时怎么查 |
| [m9-plus.md](m9-plus.md) | Pro Max 构建记录：每一步改了什么、怎么验证的 |
| [releases/](releases/) | 各版本的发布说明 |
| [firmware-audit.md](firmware-audit.md) | 固件逆向现状和改机评估 |
| [bf547-functions.tsv](bf547-functions.tsv)、[bf547-names/](bf547-names/) | BF547 主程序函数表 |
| [bf561-map.md](bf561-map.md) | BF561 图像处理器的函数和数据流 |
| [body-interface.md](body-interface.md)、[body-names.tsv](body-names.tsv) | 顶盖控制器（BODY）的通信接口 |
| [fpga-interface.md](fpga-interface.md) | FPGA 接口 |
| [luts-formats.md](luts-formats.md) | LUTS 数据包的文件格式 |
| [awb-path.md](awb-path.md) | 白平衡的计算路径 |
| [jpeg-noise.md](jpeg-noise.md)、[jpeg-quality.md](jpeg-quality.md) | JPEG 降噪、压缩质量 |
| [shadow-recovery.md](shadow-recovery.md) | 暗部高光细节（色调表） |
| [hot-pixel.md](hot-pixel.md) | 热点修复调查 |
| [mod-landing-points.md](mod-landing-points.md) | 图像管线的改机落点（3D LUT 方案，已放弃） |
| [info-page-design.md](info-page-design.md)、[info-impl-notes.md](info-impl-notes.md)、[info-edit/](info-edit/README.md) | INFO 页设计和实现 |
| [menu-restyle-plan.md](menu-restyle-plan.md)、[menu-impl-notes.md](menu-impl-notes.md) | 菜单改版设计和实现 |
| [remeter-research.md](remeter-research.md) | 二次测光的调研 |
| [delete-panel-notes.md](delete-panel-notes.md) | DELETE 快调面板的调查 |

## 常用命令

```bash
python3 tools/m9fw.py verify firmware/stock/m9-1_216.upd          # 往返校验：解包再打包必须和原文件逐字节一致
python3 tools/m9fw.py unpack firmware/stock/m9-1_216.upd work/unpacked
python3 tools/m9fw.py build mods/zh-tw-typo/mod.json -o build/zh-tw-typo/M9-1_216.UPD
python3 tools/m9fw.py diff firmware/stock/m9-1_216.upd build/zh-tw-typo/M9-1_216.UPD
tools/bfdis.sh BF547 0x9e400 0x9e510                               # 看某段代码
```

预览器：在项目根目录运行 `python3 -m http.server 8765 --bind 127.0.0.1`，打开 <http://127.0.0.1:8765/previewer/>，会自动加载原厂固件；也可以把任意 `.upd` 拖进页面。

## mod.json 格式

```json
{
  "name": "说明",
  "base": "../../firmware/stock/m9-1_216.upd",
  "base_sha256": "c3d30d71…",
  "text":    { "zh_s": { "英文原文": "新译文" } },
  "replace": { "GUI/USBLOGO": "logo.jpg" },
  "patches": [ { "file": "BF547", "addr": "0x5ecf6", "orig": "41e13412", "new": "…", "note": "…" } ]
}
```

- `text`：按语言改译文。语言代码为 `de fr it es jp zh zh_s ru`（`zh` 是繁体）。键是英文原文，可以在预览器的「界面文字」表里查。英文本身是 BF547 程序里的查表键，暂不支持修改。
- `text_add`：格式同 `text`，用来加原厂翻译表里没有的英文键（新菜单项的译文）；键已经存在时拒绝打包。八种语言都补齐时 `GUI/TRANS` 会增长约 23 KB，可在清单里加 `"trans_pack": 1` 把字符串池的 `0xFD` 填充从 4 字节降到 1 字节（省约 11 KB），让 `FONT1+FONT2+TRANS` 不碰到 `0x175b000` 的颗粒 / 日期缓冲区；默认仍为 4 字节，和原厂一致。
- `replace`：整段替换，路径见 `m9fw.py list`。JPEG 只能换成 JPEG。
- `patches`：按字节打补丁。BF547 用内存地址（加载基址 0x20000），其他段用 `offset`。`orig` 和现有字节不一致时拒绝打包。
- `base` 可以省略，改用命令行的 `--base`。

开源字体（第 145 步）用 `python3 tools/getfonts.py` 下载 F5.6 / Noto Sans / Noto Sans CJK 到 `work/fonts/`，再运行 `python3 tools/openfont.py mods/m9-plus/mod-menu144.json mods/m9-plus/mod-menu145.json` 生成 `mods/m9-plus/FONT1-aa`、`FONT2-aa` 和下一步清单；字库二进制在 `.gitignore` 里，不入库。

## 固件格式

```
.upd = [ PWAD 镜像 XOR 1021 字节循环密钥 ][ u32 0x12345678 ][ u32 CRC ]   末尾 8 字节不加密
CRC  = 反射型 CRC-32（多项式 0xEDB88320），初值 0，不做最终取反，范围是它前面的全部字节
       相机对整个文件计算，结果必须为 0（BF547 @0x9e400 / 0xd3300）
PWAD = "PWAD" | u32 条目数 | u32 目录偏移(=12)，目录项 = u32 偏移 | u32 大小 | char 名字[8]
       数据按目录顺序排列，4 字节对齐、补 0；数据块本身也可以是 PWAD（子目录）
```

| 段 | 内容 |
|---|---|
| `RULES` | 升级规则 XML：每个组件允许的 CCD、主板、机身硬件 ID 范围 |
| `LUTS/*` | 图像处理表、坏点、白场参考、ICC、白平衡、镜头校正 |
| `BF561/bf0,bf1` | 图像处理 DSP（双核），LDR 格式，带 `.map` 符号表 |
| `BODY` | 机身单片机 Renesas M16C（S-record 文本） |
| `GUI/TRANS` | 翻译表，格式见 `m9fw.py` 里的 `parse_trans` |
| `GUI/FONT1,FONT2` | 点阵字体（行高 17 和 21），末尾 20 字节是字形表信息，按 Unicode 码位索引 |
| `GUI/IMAGES/*` | 快照模式对焦引导图，320×240 JPEG |
| `FPGA` | Xilinx Spartan-3A 配置 |
| `BF547` | 主控程序（界面、升级、SD 卡），原始二进制，加载地址 0x20000，由 RedBoot 引导 |

## 相机怎么接受升级文件（BF547 1.216）

1. 开机后由**主程序 BF547** 扫描 SD 卡根目录，只认 8.3 文件名 `M9-x_yyy.UPD`（大小写不敏感）。有多个时选版本号最大的（`0x9eab8`）。文件名里的版本号只用在弹窗（`to version %d.%03d?`），相机不拿它和机身版本比较；菜单里的固件版本来自程序内部，刷完仍显示 1.216（模拟器 2026-12-14：第 40 版改名 `M9-1_240.UPD`，弹窗「1.240」，升级后闪存和原文件逐字节一致）。
2. 读末尾 8 字节，检查魔数 `0x12345678`（`0x9e468`）。
3. 对整个文件算 CRC，结果必须为 0（`0x9e400`）。
4. 解析 `RULES`，核对硬件 ID 范围（`0x9e508`）。
5. 弹出「是否更新到版本 x.yyy」，确认后写入闪存，约 180 秒。完成后提示重启，**设置会恢复默认**。

没有签名，也没有针对单个组件的校验。`tools/m9fw.py build` 生成的文件满足以上全部条件。

### 大小上限

升级时每个组件写进闪存里一块固定大小的分区（`0x77c68`–`0x77d18` 调用 `0x9e7c4`），分区首尾相连，超出就会写进下一块。开机时 `FONT1`、`FONT2`、`TRANS` 会复制进一块 4 MB 内存（`0x4bf4c` 分配，`0x4bd8c` / `0x4be1c` 复制，各自按 32 字节对齐）。复制前会检查空间，放不下的那一块会被直接跳过。`build` 会打印各项占用，超限就拒绝输出。

| 组件 | 闪存地址 | 上限 | 原厂 1.216 |
|---|---|---|---|
| FPGA | 0x20320000 | 256 KB | 150,176 字节 |
| BF561 | 0x20360000 | 512 KB | 294,592 字节 |
| GUI | 0x203E0000 | 5 MB | 3,647,672 字节（剩约 1.5 MB） |
| LUTS | 0x208E0000 | 5 MB | 4,228,656 字节 |
| BODY | 0x20EA0000 | 256 KB | 143,418 字节 |
| 内存：FONT1+FONT2+TRANS | 0x0141C700 | 4 MB | 3,378,400 字节 |

第 45 步起，这块内存从 `0x175b000` 往后给颗粒和日期印用，字体和译文实际只能用到 3,401,984 字节（第 87 步剩约 17 KB）。另外 `LUTS/PROCESS` 这一段最多 4 MiB。两条 `build` 都会检查。

### 菜单表

每个菜单是 BF547 里的一组 32 字节表项，在 `0x48d5a`–`0x48e34` 建立。主菜单在 `0x1029b4`（30 项），SET 菜单在 `0x102dcc`（7 项），工厂调试菜单在 `0x102ecc`（20 项）。

| 偏移 | 内容 |
|---|---|
| +0x00 | 英文标签指针（同时也是翻译表的键） |
| +0x04 | 设置项编号 |
| +0x0c | 显示条件位：2 表示普通 M9 显示，4 表示工厂模式，1 表示另一机型变体（含义是推断的） |
| +0x14 | 选项表指针：每条 20 字节 `{标签, 值, 0, 标志, 0}`，以空标签结束 |
| +0x1c | 处理函数：非 0 表示这一项会打开自己的界面 |

同一标签连续出现两次的，是程序运行时二选一的变体。

BF547 程序还会在 GUI 里查找一个名为 `STRTIMG` 的资源（疑似开机图片，`0x4bf3a`），原厂固件里没有这一项。

## 模拟器（emu/）

用 GDB 16.3 自带的 Blackfin 模拟器（`bf547` 型号）直接运行固件里的 BF547 主程序。屏幕上的内容是固件自己画出来的（菜单、INFO、提示框都和真机一致），不是仿制。程序和真机一样从闪存的 `app` 分区启动，字库、译文、图片从闪存的 GUI 分区读，所以在模拟器里刷改过的固件，看到的就是刷进真机后的样子。

### 交互模拟器（浏览器）

```bash
python3 emu/live.py
```

打开 <http://127.0.0.1:8770/>（只在本机监听）。页面上有相机背面的全部按键（PLAY、DELETE、ISO、INFO、SET、MENU、方向键、拇指拨轮），以及顶盖上的主开关（OFF / S / C / 自拍）、快门速度盘、快门按钮（半按 / 按到底）。另外可以换镜头（固件自带的 6-bit 编码表）、调电量、拆装底盖、插拔 SD 卡，右侧实时显示顶盖控制器和相机之间的消息。键盘快捷键见页面。

- 主开关拨到 S 就开机，启动约 10 秒。相机平时屏幕是黑的，和真机一样，按 MENU、INFO、PLAY 才有画面。
- 拨回 OFF：相机自己保存设置再断电。设置存在 `emu/work/live/nvram.bin`，下次开机还在；菜单里改的日期时间存在 `rtc.txt`。
- 2 分钟不操作会自动关机（固件自己的计时），按快门唤醒。
- 提示音（按键音、音量预览等）在浏览器里播放：固件用定时器 0 输出方波，模拟器把频率和音量传给页面。浏览器要求先点一下页面才允许出声；面板上可以关掉。原厂默认音量是 Off，要在菜单 Acoustic signal 里打开。
- 屏幕亮度（Monitor brightness）会改变页面上屏幕的明暗：固件把亮度和对比度写进液晶面板的寄存器，页面按这两个值相对「标准」档调亮或调暗。只是近似，真实面板的发光强度没有模拟。
- SD 卡是 `emu/work/sd.img`，没有就先建一张：`python3 emu/mksd.py emu/work/sd.img`（4 GB，FAT32，稀疏文件，实际只占几 MB）。往卡里拷文件（比如升级文件）要在模拟器关机时挂载：`hdiutil attach -imagekey diskimage-class=CRawDiskImage emu/work/sd.img`，拷完在访达里推出。
- 同时开第二个模拟器（各用各的闪存、设置和 SD 卡）：`python3 emu/live.py --port 8771 --state emu/work/t2`。闪存和 SD 卡默认就在 `--state` 这个文件夹里；两个模拟器用同一份闪存时，后开的那个会拒绝启动。

拍照：默认按快门拍不出照片，因为传感器、FPGA 和图像处理器 BF561 没有模拟，而且之后关机会慢（相机在等那张照片，约 2 分钟后才放弃）。给一张 DNG 当场景就能拍：

```bash
python3 tools/captest.py build/m9-plus-menu114/M9-1_216.UPD --shoot 场景.DNG --set jpg,remeter --ev=-2 --out 输出文件夹
```

- 环境变量 `M9_SCENE=场景.DNG` 打开这个功能（`emu/m9cap.c`、`emu/capture.py`）。相机固件自己走完读出、测光、白平衡、存 DNG 和 JPG、拍后回放；传感器数据、小预览图、测光格和 BF561 的输出由 `capture.py` 按 DNG 算出来。
- BF561 由 `capture.py` 算到白平衡、高光重建、曝光、颜色矩阵和曲线；去马赛克用的是普通插值，**降噪和锐化没有做**。BF547 做的部分（仿色修正、颗粒、红晕、「增强」、日期、JPG 编码）跑的是固件自己的代码。
- 「坏点屏蔽」开着的照片按固件交出来的坏点表修点（第 125 步起），所以存下来的 DNG 和相机一样是修过的。
- 快门时间、测光和对焦不是真的，曝光值来自 DNG。
- 手指按在快门上：live 命令 `h 2` 按到底、`h 1` 半按、`h 0` 松开（`h 9`：下一个「松手」的消息丢掉）。照顶盖控制器的程序做：每张拍完锁住，等主程序说可以拍，开关在 C 又还按着就接着拍（`tools/oneshot139test.py`）。

### 闪存和固件升级

`emu/mkflash.py` 用升级文件生成模拟器的闪存（`run.sh` 发现没有会自动生成）：

```bash
python3 emu/mkflash.py firmware/stock/m9-1_216.upd --out emu/work
```

生成 3 个文件：`flash.bin`（16 MB 并行闪存，各分区按升级程序的布局放好）、`fis.bin`（RedBoot 的分区目录）、`prom.bin`（传感器板上 256 KB 串行闪存里的出厂数据）。相机写闪存会真的写进这些文件，所以已经存在时要加 `--force` 才会覆盖，覆盖就是恢复出厂状态（只能在模拟器关机时做）。

分区（1.216）：`app` 1.5 MB 主程序（`0x20020000` 和 `0x201a0000` 两个位置轮换），`fpga`，`bf.ar`（BF561），`gui.ar`，`luts.ar`，`misc`（主板出厂数据），`ccddata`（传感器板出厂数据的副本，第一次开机时相机自己从 `prom.bin` 拷过来），`body`（顶盖控制器程序）。

在模拟器里完整走一遍升级（建议用第二个模拟器）：

1. 模拟器关机，把 `.UPD` 拷到 SD 卡镜像根目录。
2. 开机，出现「Do you want to update the firmware」，选 Yes。
3. 相机先核对硬件编号（来自出厂数据），然后把新主程序写到另一个位置再改目录，依次写 `bf.ar`、`fpga`、`gui.ar`、`luts.ar`、`body`，最后让顶盖控制器重启进 bootloader，由 bootloader 把 `body` 分区读走。模拟器检查每条 S-record 的校验和，好的话存到 `body.srec`。整个过程约 6 分钟。
4. 检查写进闪存的内容和升级文件是否一致：

```bash
python3 emu/mkflash.py firmware/stock/m9-1_216.upd --out emu/work/t2 --check
```

5. 关机再开机，模拟器跑的就是刚写进去的新主程序（`sim.log` 里 `[run] program:` 一行写着从哪个位置启动）。

模拟的出厂数据只有 4 条序列号记录（硬件编号都是 00，标明是模拟器数据），没有传感器校准数据。BF561 的分区对程序隐藏（`M9_FIS_HIDE`，见下），否则程序会去启动没有模拟的 BF561 然后一直等；升级时照样写入，目录结果和真机一致。

### 搭建

只需一次。GDB 源码约 24 MB，放在 `emu/dl/`：

```bash
mkdir -p emu/src && tar -xJf emu/dl/gdb-16.3.tar.xz -C emu/src
```

```bash
sh emu/patch-sim.sh
```

```bash
mkdir -p emu/build-sim && cd emu/build-sim && ../src/gdb-16.3/configure --target=bfin-elf --with-system-zlib --enable-sim-hardware --enable-sim-trace --disable-gdb --disable-gdbserver --disable-binutils --disable-ld --disable-gas --disable-gprof --disable-gold --disable-nls --disable-werror --enable-sim && make -j8 all-sim CFLAGS="-O3 -flto -mcpu=native"
```

改了 `emu/m9hle.c` 或 `emu/dv-m9.c` 以后重新编译：`make -C emu/build-sim all-sim CFLAGS="-O3 -flto -mcpu=native"`（这几个编译选项让模拟器快一倍，界面测试靠它；不要漏）。

### 批处理运行

按时间脚本按键、截屏，适合做回归测试：

```bash
M9_SD=emu/work/sd.img M9_MAX_INSNS=110000000 M9_KEYS=menu@3000,wheel_cw@3600 M9_SHOTS=3400,4000 M9_SHOT_DIR=emu/work/shots emu/run.sh
```

```bash
python3 emu/fb2png.py emu/work/shots/shot_04000.rgb shot.png --addr 0
```

屏幕缓冲区每个像素 3 字节，顺序是红、蓝、绿（画点函数 `0x3ff28`），`fb2png.py` 和交互页面都按这个顺序换算。

| 环境变量 | 作用 |
|---|---|
| `M9_MAX_INSNS=n` | 执行 n 条指令后停下，打印寄存器和中断状态 |
| `M9_KEYS=menu@3000,up@4500+300` | 在模拟时间（毫秒）按键，默认按住 150 ms。按键名：`info set key_t`(ISO) `key_x`(DELETE) `key_v`(PLAY) `menu up down left right wheel_cw wheel_ccw` |
| `M9_SHOTS=2000,5000` | 在这些时间把屏幕（320×240 RGB，内存 `0x9fe400`）存到 `M9_SHOT_DIR`（默认 `emu/work/shots`） |
| `M9_MCU_SEND=3000:c37d00c1` | 顶盖控制器在这个时间发一条消息（十六进制），格式见下表 |
| `M9_SD=卡.img` | 插入 SD 卡（原始磁盘镜像） |
| `M9_FLASH=路径/flash.bin` | 用另一套闪存（同目录下的 `fis.bin` `prom.bin` `body.srec` 一起换） |
| `M9_APP=文件` | 不从闪存启动，直接运行这个主程序映像（装到 `0x20000`），闪存不动 |
| `M9_FIS_HIDE=bf.ar` | 对程序隐藏的分区（默认 `bf.ar`；设成空字符串就不隐藏） |
| `M9_CFI_TRACE=1` | 打印程序对闪存发的每条命令 |
| `M9_BEEP_LOG=1` | 打印每次提示音的开始（频率、音量）和结束 |
| `M9_NVRAM=路径` / `M9_RTC=路径` | 把相机设置 / 时钟偏移存进文件 |
| `M9_GPIO=A15=0` | 固定某个输入脚的电平（例：A15=0 底盖拆下） |
| `M9_DUMP=路径` | 停下时把 64 MB 内存存到文件 |
| `M9_MCU_LOG=1` `M9_SD_LOG=1` `M9_SPI_LOG=1` `M9_MSG_LOG=1` `M9_KEY_LOG=1` | 打印顶盖控制器命令、SD 卡命令、SPI 传输、任务间消息、按键时的中断状态 |
| `M9_TRACE_PCS=a,b` `M9_WATCH=lo-hi` `M9_PCLOG=from:n` `M9_PC_SAMPLE=n` | 调试：到达地址时打印调用链、监视内存读写、记录 PC |
| `M9_SCENE=场景.DNG` | 按快门时用这张 DNG 当画面（见上面「拍照」） |
| `M9_COVER=路径` | 停下时存下执行过哪些指令（`tools/covercheck.py`、`tools/deadcode.py` 用） |
| `M9_SIM=路径` | 用另一个编译好的模拟器 |
| `M9_OFF_PC=地址` / `M9_FB=地址` | 关机的地方、屏幕内存的位置（十六进制），不用管 |
| `M9_QUIET_SLOTS=1` / `M9_QUIET_MMR=1` | 不打印 RedBoot 调用 / 未建模寄存器的首次访问 |

### 模拟了什么

| 部件 | 怎么接到 BF547 | 模型 |
|---|---|---|
| 背面按键 | 端口 E 的 2×3 矩阵（PE6/PE4 行，PE3/5/7 列）+ PJ2–PJ6 直连，PINT3 中断 | `m9hle.c` |
| 拇指拨轮 | 旋转计数器 CNT（`0xffc04200`），计数加一选择项下移 | `dv-m9.c` |
| 顶盖控制器（M16C，固件里的 `BODY`） | SPI0 + PE10 就绪脉冲 + PG12 请求线 | `m9hle.c`：应答相机的命令，按页面操作发消息 |
| SD 卡 | SDH 控制器（`0xffc03900`）+ DMA22，PH2 插卡检测，PH0 写保护 | `dv-m9.c`：SDHC 卡，读写镜像文件 |
| 时钟芯片 | SPI2，片选 PJ8（高有效），16 位字，BCD 寄存器 | `m9hle.c`：本机时间 + 偏移 |
| 液晶面板控制器 | SPI2，时钟极性 1 的 16 位字（高字节寄存器号，低字节数值，低位先发） | `m9hle.c`：记下亮度（寄存器 0）和对比度（寄存器 4），交互页面据此调屏幕明暗 |
| 蜂鸣器 | 定时器 0 PWM 方波，PB8 切到定时器功能时出声，PE8 选音量 | `m9hle.c`：交互页面播放 |
| 通用定时器 0–10 | `0xffc01600`、`0xffc00600`，组寄存器 `0xffc01680`、`0xffc00640` | `m9hle.c`：PWM 模式按周期产生中断（固件用它计时，比如每声提示音的长度） |
| 底盖 | PA15（0 = 拆下），PINT0 中断；开着机换卡后，合上底盖时固件重新读卡 | `m9hle.c`；开着机换卡要按这个顺序：开底盖、换卡、合底盖 |
| 电源 | 程序用 PB2 自己维持供电，关机时在 `0x72b02` 放开 | 到这里模拟器就停下 |
| 并行闪存（Intel 28F128P30T，16 MB） | 外部总线 bank 0，`0x20000000` | 模拟器自带的 CFI 设备，补上了缓冲写入（`0xE8`）和写回文件，按真实芯片分块（127×128 KB + 4×32 KB） |
| 分区目录（RedBoot FIS） | RedBoot 调用表 `0x5c` | `m9hle.c`：读写 `fis.bin` |
| 传感器板出厂数据（M25P20 类串行闪存，256 KB） | SPI1，片选 PA9 | `m9hle.c`：读、写、擦，存 `prom.bin` |
| 顶盖控制器的 bootloader | 同顶盖控制器 | `m9hle.c`：升级时接收 `body` 程序并检查 |

顶盖控制器发给相机的消息（相机回 `[id, 00]`）：

| 消息 | 含义 |
|---|---|
| `90 01 00 00` / `90 00 00 00` | 半按快门 / 松开 |
| `90 03 00 00` / `90 08 00 00` | 快门按到底 / 松开（相机随后用命令 `33` 读曝光数据） |
| `90 02 n 00` / `90 04 n 00` / `90 05` | 自拍开始 n 秒 / 剩 n 秒 / 关掉倒计时窗口（`90 05` 必须是 2 字节） |
| `a0` | 主开关拨到 OFF：相机发 `13 05`，用命令 `28` 把设置写回控制器，然后断电 |
| `c0 编码` | 装上镜头（6-bit 编码），相机回 50 字节镜头数据，INFO 显示镜头名 |
| `c1 n` | 电量 n%（低于约 25% 告警，1% 提示关机） |
| `c3 lo hi flags` | 快门速度：低 2 位 0=A 1=M 2=Bulb，第 2 位=无效（显示 ---），高 2 位单位 0=秒 1=x.y 秒 3=1/x 秒 |
| `a1 02 00 00` | 「电量低，相机进入省电模式」 |
| `e0` / `e1 偏移(4) n` / `e2 状态` | bootloader：问程序长度 / 要一段程序 / 写完了（0 = 成功） |
| `d0 81` | 「快门故障」 |
| `91 …`（27–30 字节） | 拍摄后的曝光数据（字段含义见 `m9hle.c`） |

相机发给控制器的命令：`13`（状态）、`19`（表）、`23 idx lo hi`（参数）、`28`/`29`（写/读控制器里 3 KB 的非易失存储，相机的设置就存在这里）、`33`（读 27 字节曝光数据）、`06`（升级时让控制器重启进 bootloader）。

### 文件

- `emu/m9hle.c`：M9 专用部分，编进模拟器。代替 RedBoot 提供调用表（`0x03ffff00`），按键和 GPIO，顶盖控制器，时钟芯片，定时脚本，交互模式。
- `emu/dv-m9.c`：模拟器缺的两个设备：SD 主控 + SDHC 卡，旋转计数器。
- `emu/patch-sim.sh`：对模拟器源码的全部改动，可重复执行。包括几处模拟器本身的错误（64 位 macOS 上相对跳转目标算成 0；核心定时器分频算反；SPI 和 DMA 只是空壳），让程序像被 RedBoot 启动那样从中断级 15 开始运行，以及把上面两个设备加进 BF547。
- `emu/run.sh`：像 RedBoot 一样从闪存 `app` 分区取出主程序再运行，闪存用 Intel CFI 设备挂在 `0x20000000`，内存 64 MB。
- `emu/mkflash.py`：从升级文件生成闪存、分区目录和出厂数据；`--check` 核对闪存和升级文件。
- `emu/live.py` + `emu/live/index.html`：交互模拟器。
- `emu/m9cap.c` + `emu/capture.py`：拿一张 DNG 当场景拍照，代替传感器、FPGA 和 BF561。
- `emu/mksd.py`：做 SD 卡镜像。`emu/fb2png.py`：屏幕转 PNG。

程序设置的内存保护表只允许在内存 0–8 MB 和闪存前 4 MB 执行代码，所以 RedBoot 服务的假入口放在闪存 `0x202ff000` 附近（真机上 RedBoot 就在这一段）。

## 真机验证记录

| 日期 | 机身 | 刷入 | 结果 |
|---|---|---|---|
| 2026-12-09 | M9，原厂 1.216 | `mods/zh-tw-typo`（同版本号 `M9-1_216.UPD`，翻译表改 3 个字节） | 相机接受升级，开机正常，繁体提示显示「將相機對準」。确认：自制 CRC 正确、同版本号会弹出升级提示、只改数据的流程可行 |
| 2026-12-09 | 同上 | `mods/text-grow`（译文变长，翻译表 +32 字节，GUI 里后面的图片和字库整体后移） | 相机接受升级，开机和使用正常。确认：译文可以变长，GUI 里的资源位置改变后相机照常读取 |
| 2026-12-10 | 同上 | `mods/m9-plus` v1（第一次改 BF547 代码：INFO 双卡片 + 自动白平衡细调 + 暗部色调表） | 相机接受升级，开机正常，INFO 页正常。回放全黑：白平衡为手动且自定义增益被重置为 0，原厂同样如此，与改动无关（见 [docs/m9-plus.md](m9-plus.md)） |

## 改之前先看

[改固件检查清单](safety-checklist.md)：第 45 版的教训，动手前、打包前、上机、排查各一段。

## 上机风险分级

升级程序就在 BF547 里，所以**只要 BF547 还能正常启动，就能用 SD 卡刷回原厂固件**。

| 级别 | 改动 | 改坏了能否用 SD 卡恢复 |
|---|---|---|
| 0 | 原样刷入原厂 1.216 | 等同官方升级 |
| 1 | 只改文字（`GUI/TRANS`） | 能，BF547 没有变。但开机时会读翻译表，所以格式必须正确 |
| 2 | 改图片、字体、`LUTS` | 能，前提是主程序读这些数据时不会崩溃 |
| 3 | 改 BF561、FPGA、BODY | 不确定：可能导致拍照或硬件异常，但主程序大概率还能启动 |
| 4 | 改 BF547 | **不能**：开机进不了主程序就没有升级入口，只能走 RedBoot 串口或 JTAG（拆机，目前没有资料） |

**第一次上机测试的步骤**。两个测试版任选一个，都只改翻译表，大小不变：
- `mods/zh-tw-typo`：只改繁体错字「相繼」→「相機」，和原厂差 7 个字节。
- `mods/first-test`：在上面的基础上，再把简体主菜单第 4 项「高级」改为「过片」，差 12 个字节。

下面的命令以 `first-test` 为例，用另一个版本就把路径换成 `build/zh-tw-typo/`：

1. 电池充满。准备一张**只放原厂 `M9-1_216.UPD`** 的救援卡，另一张卡放改版。
2. 改版卡：在相机里格式化，然后在 Mac 上拷到根目录。`-X` 不带扩展属性，再删掉 macOS 生成的 `._` 文件：
   ```bash
   cp -X build/first-test/M9-1_216.UPD "/Volumes/卡名/M9-1_216.UPD" && rm -f "/Volumes/卡名/._M9-1_216.UPD"
   ```
   拷完核对 `shasum -a 256` 和构建输出的一致。
3. 插卡、开机、等 3 秒，确认更新，等完成提示（约 3 分钟），然后关机再开机。
4. 升级会把设置恢复默认（包括语言）。把语言切到简体中文，主菜单第 4 项应显示「过片」（原厂是「高级」）。想验证繁体：切到繁体中文，在 SET 菜单里把白平衡设为手动测光，提示应显示「將相機對準」（原厂是「相繼」）。
5. 更新完成后把卡上的 `.UPD` 删掉。相机不比较机身版本，不删的话每次开机都会提示更新。

升级过程中不要关机、不要取卡、不要开底盖。

可能出现的情况：

| 现象 | 含义 | 处理 |
|---|---|---|
| 开机不弹升级提示 | 文件名不对（同版本号已在真机上确认会弹提示） | 确认文件名是 `M9-1_216.UPD` 且在卡的根目录 |
| 「Update file is corrupt」 | 相机算出的 CRC 不对 | 什么都不会写入，相机不受影响；把现象告诉开发者 |
| 「Update file is incompatible with your camera」 | `RULES` 硬件 ID 不匹配 | 同上，不会写入 |
| 升级中途报「Update failed」 | 写闪存出错 | 不要拔电池，换救援卡刷原厂固件 |
