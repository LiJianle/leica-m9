# Leica M9 固件增强 · m9-plus

<p align="center"><img src="docs/readme/hero.png" alt="m9-plus 的 INFO 页、菜单和白平衡偏移面板" width="100%"></p>

这是一个基于徕卡官方 M9 固件 **1.216** 的非官方增强版，主要改了三方面：

- **界面**：重新设计了菜单、INFO 页、对话框和回放界面。
- **图像**：加了自动白平衡细调、白平衡偏移、暗部高光细节、高感降噪，还有可以在相机里自己检测坏点的「坏点屏蔽」。
- **其他**：回放快速预览；镜头表补上了 M9 之后推出的新镜头。

所有改动都来自对原厂固件的逆向分析。每一版都先在自制的 M9 模拟器里完整测试（开机、菜单、刷机、刷回原厂），然后才刷进作者自己的 M9。

> [!WARNING]
> 这是非官方固件，和徕卡公司没有任何关系，刷机风险自负。动手之前请先读一遍 [风险与恢复](#风险与恢复)。

**[⬇ 下载最新版](https://github.com/LiJianle/leica-m9/releases/latest)** · [功能](#功能) · [界面预览](#界面预览) · [安装](#安装) · [坏点屏蔽](#坏点屏蔽怎么用) · [常见问题](#常见问题) · [English](#english)

## 功能

### 界面

| 位置 | 改动 |
|---|---|
| **菜单** | 深色卡片式的行，当前项左边有一道红条。只有 2–3 个选项的设置直接在这一行里左右切换；选项多的在圆角面板里选，面板上标出已保存的值和位置条 |
| **子页面** | ISO 改成 3 列网格；日期、时间拆成几张卡片；确认框换成大号的「否 / 是」按钮 |
| **INFO 页** | 上排两张大卡片，用点阵大数字显示电量和可拍张数；下排三张小卡片显示 SD 卡剩余空间、快门速度和镜头 |
| **回放** | 新的顶栏和删除菜单，另加一页回放信息页：直方图、曝光和文件信息、拍摄信息 |
| **语言** | 新加的设置跟随相机语言：简体中文、繁体中文各显示中文，其他语言显示英文 |

### 图像

这些开关都在 MENU 的最下面，关机后会记住。任何一项关掉后，相机的处理和原厂完全一样。

| 功能 | 作用 | 什么时候生效 |
|---|---|---|
| **自动白平衡细调** | 原厂先估算一次白平衡，再用画面里接近中性灰的区域修正一次。DNG 记录的白平衡、液晶屏回放和 JPEG 三者一致 | 白平衡 = 自动 |
| **暗部高光细节** | 换掉 JPEG 的色调曲线：暗部和中间调不变，高光从亮度 200 开始柔和过渡，白色不容易一下子过曝 | 反差 = 标准；只影响 JPEG |
| **白平衡偏移** | 在冷 / 暖、绿 / 品红两个方向上各可以偏 ±9 格，一格约 3.5 mired。用方向键在面板上移动，SET 保存 | 所有白平衡模式 |
| **高感降噪** | ISO 400 起打开相机自带色彩降噪的最强档，去掉彩色噪点，亮度颗粒保留 | 锐度 = 标准；只影响 JPEG |
| **坏点屏蔽** | 在相机里检测传感器上新出现的热点和坏点，之后每张照片（DNG 和 JPEG）都用相机原厂的坏点修复程序把它们修掉。见 [坏点屏蔽怎么用](#坏点屏蔽怎么用) | 开启，并且卡上有坏点表 |

### 其他

- **回放快速预览**：回放 DNG 时先显示文件里自带的小预览图，不用干等整张 RAW 读完。这个功能固定开启。
- **镜头表**：加了 5 支 M9 之后推出的镜头。50 f/1.2 复刻版和 35 f/1.4 钢圈复刻版和老版本光学结构相同，所以直接沿用老版本的暗角校正；其他 3 支只有名字和焦距，不做校正。

  | 镜头 | 识别方式 | 镜头校正 |
  |---|---|---|
  | Noctilux-M 50 f/1.2 ASPH. 11686（2021 复刻） | 6-bit 编码自动识别 | 和 11820 相同 |
  | Summilux-M 35 f/1.4 钢圈 11301（2022 复刻） | 6-bit 编码自动识别 | 和 11870 相同 |
  | APO-Summicron-M 35 f/2 ASPH. 11699 | 6-bit 编码自动识别 | 无 |
  | Noctilux-M 35 f/1.2 ASPH. 11635 | 只能在手动列表里选 | 无 |
  | Summicron-M 66 f/2 11099 | 只能在手动列表里选 | 无 |

## 界面预览

所有截图都来自模拟器，跑的是真实的固件代码，所以和相机屏幕逐像素一致。截图放大了 2 倍。

### 原厂 vs m9-plus

每组左边是原厂 1.216，右边是 m9-plus。

<p align="center"><img src="docs/readme/vs_info.png" alt="INFO 页：原厂和 m9-plus" width="100%"></p>
<p align="center"><sub>INFO 页。原厂不认识新的 APO-Summicron 35 f/2，显示「无编码」</sub></p>
<p align="center"><img src="docs/readme/vs_menu.png" alt="菜单：原厂和 m9-plus" width="100%"></p>
<p align="center"><sub>菜单</sub></p>
<p align="center"><img src="docs/readme/vs_pop.png" alt="选项弹窗：原厂和 m9-plus" width="100%"></p>
<p align="center"><sub>只有三个选项的设置：原厂弹出一个框，m9-plus 在行内左右切换</sub></p>
<p align="center"><img src="docs/readme/vs_set.png" alt="SET 菜单白平衡：原厂和 m9-plus" width="100%"></p>
<p align="center"><sub>SET 菜单里的白平衡</sub></p>
<p align="center"><img src="docs/readme/vs_iso.png" alt="ISO：原厂和 m9-plus" width="100%"></p>
<p align="center"><sub>ISO</sub></p>
<p align="center"><img src="docs/readme/vs_confirm.png" alt="确认框：原厂和 m9-plus" width="100%"></p>
<p align="center"><sub>确认框</sub></p>

### 菜单

<p align="center"><img src="docs/readme/menu.png" alt="菜单第一页和最下面的新设置" width="100%"></p>
<p align="center"><sub>左：菜单第一页　右：最下面是新加的设置</sub></p>
<p align="center"><img src="docs/readme/inline.png" alt="行内切换和选项面板" width="100%"></p>
<p align="center"><sub>左：两个选项在行内左右切换　右：选项多的设置在面板里选</sub></p>
<p align="center"><img src="docs/readme/more.png" alt="日期设置和删除菜单" width="100%"></p>
<p align="center"><sub>左：日期设置　右：回放时按删除键</sub></p>

### 白平衡偏移

<p align="center"><img src="docs/readme/wb.png" alt="白平衡偏移面板" width="100%"></p>
<p align="center"><sub>红点是正在选的位置，白框是已保存的位置。冷 / 暖、绿 / 品红各 ±9 格</sub></p>

### 坏点屏蔽

<p align="center"><img src="docs/readme/pixmap.png" alt="坏点屏蔽选项和提示页" width="100%"></p>
<p align="center"><img src="docs/readme/pixmap2.png" alt="正在检测和检测结果" width="100%"></p>

### 回放信息页 · 镜头

<p align="center"><img src="docs/readme/playinfo.png" alt="回放信息页" width="49%"></p>
<p align="center"><sub>回放信息页：直方图、曝光和文件信息、拍摄信息</sub></p>
<p align="center"><img src="docs/readme/lens.png" alt="自动识别新镜头和手动镜头列表" width="100%"></p>
<p align="center"><sub>左：自动识别出 APO-Summicron 35 f/2　右：手动列表最后是新加的 5 支镜头</sub></p>

### English

<p align="center"><img src="docs/readme/english.png" alt="English menu and WB shift panel" width="100%"></p>
<p align="center"><img src="docs/readme/english2.png" alt="English pixel mapping popup and guide" width="100%"></p>

## 安装

**准备**
- 电池充满电。
- 一张 SD 卡，最好先在相机里格式化。
- 先下载徕卡官方的 1.216 固件存好，想刷回原厂时要用。

**步骤**
1. 从 [Releases](https://github.com/LiJianle/leica-m9/releases/latest) 下载 `M9-1_216.UPD`，拷到 SD 卡的根目录。**文件名不要改**，相机只认这个名字。
   Mac 用户可以用下面的命令拷贝，免得卡上多出 `._` 开头的隐藏文件：
   ```bash
   cp -X M9-1_216.UPD "/Volumes/卡名/" && rm -f "/Volumes/卡名/._M9-1_216.UPD"
   ```
2. 插卡，开机。几秒后屏幕上会问要不要更新固件，选「是」。
3. 等大约 3 分钟。**这段时间里不要关机、不要取卡、不要打开底盖。**
4. 提示完成后关机，再开机。升级会把相机设置恢复成默认值（语言也会恢复），要重新设一遍。
5. 如果卡上还留着 `.UPD` 文件，把它删掉，不然每次开机都会问要不要更新。

升级后菜单里的固件版本仍然显示 **1.216**：版本号必须和原厂一样，相机才肯接受这个文件。

**刷回原厂**：步骤完全一样，换成徕卡官方的 `M9-1_216.UPD` 就行，所有改动都会消失。卡上的 `PIXMAP.BIN`（坏点表）可以顺手删掉。

## 坏点屏蔽怎么用

<img src="docs/readme/pixmap.png" alt="" width="60%">

1. 对着白墙或者阴天的天空拍 **3 张 DNG**。拍的时候把对焦拧到最近，让画面完全糊掉，曝光正常就行，不要过曝。建议用 ISO 800 左右：热点在高 ISO 下更明显，更容易检测全。
2. 打开 MENU，进「坏点屏蔽」，选「检测坏点」，在提示页选「拍好了」。
3. 大约 10 秒后屏幕会告诉你一共找到多少个点。坏点表存在卡的根目录，文件名是 `PIXMAP.BIN`，菜单里这一项会显示「开启 N点」。

- 检测用的是卡上最新文件夹里最新的 3 张 DNG。
- 坏点表存在卡上，不在相机里：换卡时把 `PIXMAP.BIN` 一起拷过去，或者在新卡上重新检测一次。删掉这个文件，坏点屏蔽就失效。
- 再检测一次会覆盖旧表。传感器会随时间出现新的热点，隔一段时间重新检测一次就好。
- 相机出厂时自带一份坏点表，和这里的坏点表是两回事。出厂表一个字节都没改，两份表都会生效。修复用的是相机原厂的同一个程序：每个坏点用周围同颜色的像素替换。几十个点的修复耗时不到 1 毫秒。

## 安全原则

- **不碰**快门时序、传感器读出和电源相关的代码。
- **不改**出厂校准数据，包括出厂坏点表、白平衡校准、ISO 增益和机身数据。
- 每个图像功能都能在菜单里关掉，关掉后相机的处理和原厂完全一样。
- 每一版发布前都在模拟器里测过：开机、菜单、完整刷机、重启、刷回原厂。
- 固件里的升级程序本身没有改动。

## 风险与恢复

**只要相机还能正常开机，就随时可以用 SD 卡刷回原厂固件。**

真正的风险在于：这个固件改了主控程序（BF547）的代码。万一某个改动导致相机连开机都进不去，SD 卡升级的入口也就没有了，只能送修，或者拆机用调试接口恢复。为了把这种可能降到最低，每一版都先在模拟器里跑完整套开机、刷机、刷回测试，作者自己的 M9 也一直在用。但模拟器不是真相机，硬件个体也有差异，所以无法保证百分之百安全。

只在 Leica M9 上测试过。M9-P 和 M9 Monochrom 没有测试过，不建议刷。

## 常见问题

**DNG 会被改吗？**
RAW 像素数据不变，只有两处例外：
- 坏点屏蔽修掉的那些点；
- 白平衡细调和白平衡偏移会改变 DNG 里记录的拍摄白平衡。这只是一个标记，在 Lightroom 等软件里随时可以改。

暗部高光细节和高感降噪只影响 JPEG。

**拍照会变慢吗？**
- 高感降噪在 ISO 400 以上会让 JPEG 处理时间长一些。
- 坏点屏蔽几乎不耗时。
- 只拍 DNG 时没有区别。

**能只要其中几个功能吗？**
图像功能每个都能单独开关。界面改动不能单独关，不想要的话只能刷回原厂。

**有已知的问题吗？**
- 反差选「中低」时，用的是「暗部高光细节」的曲线：原厂的「中低」曲线被换掉了。
- 锐度选「中高」时，得到的是标准锐化加新的降噪。
- INFO 页的卡片标题和回放信息页的标签只有中文。

## 开发

这个项目里有：
- **自制的 M9 模拟器**：在 GDB 的 Blackfin 模拟器里运行相机的主控程序，带浏览器操作界面，可以按键、换镜头、插拔 SD 卡、刷固件；
- **固件解包和打包工具**；
- **每一步改动的源码**（汇编生成器），以及详细的逆向笔记。

- 开发说明：[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)（固件格式、模拟器、工具）
- 每一步的改动和测试记录：[docs/m9-plus.md](docs/m9-plus.md)
- 每一版的修改定义：`mods/m9-plus/mod-menuNN.json`，生成脚本在 `tools/`

原厂固件和它的数据表是徕卡的版权，不放在仓库里。想自己从源码生成固件：
1. 从徕卡官网下载 1.216，放到 `firmware/stock/m9-1_216.upd`；
2. 运行下面两条命令。生成的文件和 Releases 里的逐字节相同，sha256 一致。

```bash
python3 tools/mkdata.py      # 从原厂固件生成改过的数据表（色调表、镜头表、空坏点表）
python3 tools/m9fw.py build mods/m9-plus/mod-menu29.json -o build/M9-1_216.UPD
```

## 许可

- 本仓库的代码和文档采用 MIT 许可，见 [LICENSE](LICENSE)。
- Releases 里的升级文件包含修改过的徕卡固件。徕卡固件的版权归 Leica Camera AG 所有，这些文件只供 M9 机主自用。
- Leica 和 M9 是 Leica Camera AG 的商标。本项目和徕卡公司没有任何关系。

## English

**m9-plus** is an unofficial enhanced firmware for the **Leica M9**, based on the official firmware 1.216.

**What's new**
- **Interface**: a redesigned menu, INFO page, dialogs and playback screens.
- **Image options**, all switchable at the bottom of MENU; switched off, the camera behaves exactly like stock:
  - auto white balance refinement;
  - white balance shift, ±9 steps on the amber/blue and green/magenta axes;
  - a softer highlight tone curve for JPEG;
  - chroma-only high-ISO noise reduction for JPEG;
  - **in-camera pixel mapping**: shoot 3 defocused DNGs of a white wall, then run the detection; the hot pixels found are masked in every DNG and JPEG.
- **Other**: fast DNG playback, which shows the embedded preview first, and 5 newer lenses added to the lens table.

The new settings follow the camera language: Chinese for Simplified and Traditional Chinese, English for all other languages.

**Install**
1. Copy `M9-1_216.UPD` from [Releases](https://github.com/LiJianle/leica-m9/releases/latest) to the root of an SD card. Keep the file name.
2. Turn the camera on and confirm the update.
3. Wait about 3 minutes. Don't power off during the update.

Flashing Leica's official 1.216 the same way restores stock.

Every build is tested in a custom M9 emulator first: boot, menus, full update, back to stock. Use at your own risk. This project is not affiliated with Leica Camera AG.
