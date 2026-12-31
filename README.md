# Leica M9 Pro Max

<p align="center"><img src="docs/readme/hero.png" alt="Pro Max 的 INFO 页、DELETE 快调面板和画质设置" width="100%"></p>

基于徕卡官方 M9 固件 **1.216** 的非官方增强版：

- **图像**：动态范围优化（含高光重建）、曝光矫正、AWB 矫正、白平衡偏移、高 ISO 降噪、高质量 JPG、坏点屏蔽。
- **操作**：按住 DELETE 直接调参数；C 档和自拍档可以当个人设定的快捷键。
- **胶片模拟**：5207、800T（高光红晕）、颗粒效果、日期水印。
- **界面**：新的菜单、INFO 页、对话框、回放界面和字体；INFO 页下面三格可以自选，能直接改值。所有新增界面文字支持八种相机语言（第 144 步），拉丁字体为全开源 F5.6 + Noto Sans / Noto Sans CJK（第 145 步）。
- **其他**：回放快速预览；镜头表加了新镜头；镜头型号写进照片的 EXIF。

> [!WARNING]
> 这是非官方固件，和徕卡公司没有任何关系，刷机风险自负。动手之前请先读一遍 [风险与恢复](#风险与恢复)。

## 下载与安装

**[⬇ 下载最新版](https://github.com/LiJianle/leica-m9/releases/latest/download/M9-2_014.UPD)**（点击直接下载 `M9-2_014.UPD`，v1.4；历史版本见 [Releases](https://github.com/LiJianle/leica-m9/releases)）

点了没反应请用电脑浏览器打开本页。

0. 先看 MENU →「固件」是不是 1.216，不是的话先刷一次[原厂 1.216](#风险与恢复)。
1. 把 `M9-2_014.UPD` 放到 SD 卡根目录，**文件名不要改**，卡上只放这一个 `.UPD`。
2. 电池充满，插卡开机，提示更新到 2.014 时选「是」。
3. 等大约 3 分钟，完成后关机再开。**更新时不要关机、不要取卡。**
4. 刷完删掉卡上的 `M9-2_014.UPD`。

- 作者只在 M9 上验证过；有用户在 M9-P 和 M-E 上刷成功过。M Monochrom、M（Typ 240）等其他机型**不能刷**。
- 文件名里的 2.014 只是 Pro Max 的版本号（2.0xx = Pro Max 1.x），刷完 MENU →「固件」仍显示 1.216。
- **刷回原厂**：同样的步骤，换成[原厂 1.216](#风险与恢复)。

## 功能

### 图像

开关在 MENU 最下面的「画质设置」和「胶片模拟」里，关机后会记住，关掉就和原厂一样。除了坏点屏蔽，都跟着**用户个人设定**走。

| 功能 | 作用 | 生效条件 |
|---|---|---|
| **动态范围优化** | 标准 / 增强两档，按画面自动调：大光比画面暗部多提，低反差画面几乎不动；高光重建多保留约 0.5 EV | 反差 = 标准，胶片风格 = 关闭；只影响 JPG |
| **曝光矫正** | 拍完后在机内微调亮度：整张偏暗的提亮（最多 1.2 EV），过亮的压暗（最多 1 EV），正常的不动；逆光照片只提亮暗部（要同时开着动态范围优化） | JPG 直接改好；DNG 只写入建议的曝光值，RAW 数据不变 |
| **AWB 矫正** | 在原厂自动白平衡的基础上，再用画面里的中性灰修正一次，幅度有上限 | 白平衡 = 自动 |
| **白平衡偏移** | 冷 / 暖、绿 / 品红各 ±9 格 | 所有白平衡模式 |
| **高 ISO 降噪** | ISO 400 起去掉彩色噪点，保留亮度颗粒 | 只影响 JPG |
| **高质量 JPG** | 精细 JPG 质量 97 → 99，文件约为原来的 1.6 倍，可拍张数相应变少 | JPG 精细，颗粒效果关闭；只影响 JPG |
| **坏点屏蔽** | 在相机里检测坏点，之后拍的照片（DNG 和 JPG）自动修掉。见[怎么用](#坏点屏蔽怎么用) | 开启，并且卡上有坏点表 |

### 胶片模拟

只影响 JPG，DNG 不变。

| 功能 | 选项 |
|---|---|
| **胶片风格** | 关闭 / 5207（日光型电影卷，干净通透）/ 800T（灯光型，亮光周围带红晕） |
| **颗粒效果** | 关闭 / 弱 / 中 / 强 |
| **日期水印** | 关闭 / 年月日 / 年月 / 月日 / 月日时 |

### DELETE 快调面板

用法和 ISO 键一样：

- **按住 DELETE** 弹出面板，左右键换参数，上下键或拨轮改值，马上生效；松手约 2 秒后消失，下次打开停在上次的参数。回放时 DELETE 还是删除。
- **选功能**：MENU →「快捷操作」→「DELETE 快调面板」，12 项里最多选 5 项。面板也可以在这里关掉。

<p align="center"><img src="docs/readme/panel.png" alt="DELETE 快调面板和它的设置页" width="100%"></p>
<p align="center"><sub>左：按住 DELETE　右：选面板里的功能</sub></p>

### C 档 / 自拍档

给两个档位各指定一套个人设定，拨过去就换好，拨回 S 恢复原来的设置。在 MENU →「快捷操作」里选：

| 选项 | C 档 | 自拍档 |
|---|---|---|
| **关闭**（默认） | 原厂连拍 | 原厂自拍 |
| **使用当前配置** | 把现在的设置存给 C 档 | 把现在的设置存给自拍档 |
| **个人设定 1–4** | 用这一套 | 用这一套 |

- 选了设定以后，C 档按一下拍一张，自拍档按下就拍。
- 「使用当前配置」存在 SD 卡上（`CMODE.BIN`）。关机后换另一张卡，要重新存一次。

<p align="center"><img src="docs/readme/cmode.png" alt="给 C 档和自拍档选个人设定" width="100%"></p>
<p align="center"><sub>左：给 C 档选个人设定　右：两个档位各用一套</sub></p>

### INFO 页布局

下面三格默认是 SD 卡 / 快门速度 / 镜头，可以从 14 项里选：ISO、白平衡、曝光补偿、保存格式、曝光矫正、镜头、快门速度、SD 卡、胶片风格、颗粒效果、日期水印、动态范围优化、AWB 矫正、个人设定。

- **选内容**：MENU →「快捷操作」→「INFO 页布局」。左右选格，上下换项目，SET 保存。
- **直接改值**：在 INFO 页按方向键选中一格，上下键或拨轮改值，SET 退出。快门速度和 SD 卡只能看。

<p align="center"><img src="docs/readme/infocells.png" alt="在 INFO 页上直接改胶片风格和白平衡" width="100%"></p>
<p align="center"><sub>左：改胶片风格　右：改白平衡</sub></p>
<p align="center"><img src="docs/readme/infocells2.png" alt="选择三格内容的设置页和自选后的 INFO 页" width="100%"></p>
<p align="center"><sub>左：选三格内容　右：换成胶片风格 / 白平衡 / 曝光补偿后的 INFO 页</sub></p>

### 其他

- **回放快速预览**：回放 DNG 时先显示内嵌的预览图，不用等整张 RAW 读完。
- **SET 页曝光补偿**：光标移到这一行就显示标尺，左右键直接调，自动保存。
- **右键进入**：MENU 和 SET 页里按 → 和 SET 一样，能进子页、打开选项。「画质设置」里只有开 / 关的，按一下直接切换。
- **镜头信息**：编码镜头的品牌和型号写进 DNG 和 JPG 的 EXIF。
- **镜头表**：加了 5 支 M9 之后推出的镜头。

  | 镜头 | 识别方式 | 镜头校正 |
  |---|---|---|
  | Noctilux-M 50 f/1.2 ASPH. 11686（2021 复刻） | 6-bit 编码自动识别 | 和 11820 相同 |
  | Summilux-M 35 f/1.4 钢圈 11301（2022 复刻） | 6-bit 编码自动识别 | 和 11870 相同 |
  | APO-Summicron-M 35 f/2 ASPH. 11699 | 6-bit 编码自动识别 | 无 |
  | Noctilux-M 35 f/1.2 ASPH. 11635 | 只能在手动列表里选 | 无 |
  | Summicron-M 66 f/2 11099 | 只能在手动列表里选 | 无 |

## 原厂 vs Pro Max

**每组左边是原厂 1.216，右边是 Pro Max。** 截图来自模拟器，和相机屏幕一致，放大了 2 倍。

<p align="center"><img src="docs/readme/vs_info.png" alt="INFO 页：原厂和 Pro Max" width="100%"></p>
<p align="center"><sub>INFO 页</sub></p>
<p align="center"><img src="docs/readme/vs_menu.png" alt="菜单：原厂和 Pro Max" width="100%"></p>
<p align="center"><sub>菜单</sub></p>
<p align="center"><img src="docs/readme/vs_pop.png" alt="选项弹窗：原厂和 Pro Max" width="100%"></p>
<p align="center"><sub>只有三个选项的设置：原厂弹出一个框，Pro Max 在行内左右切换</sub></p>
<p align="center"><img src="docs/readme/vs_set.png" alt="SET 菜单白平衡：原厂和 Pro Max" width="100%"></p>
<p align="center"><sub>SET 菜单里的白平衡</sub></p>
<p align="center"><img src="docs/readme/vs_iso.png" alt="ISO：原厂和 Pro Max" width="100%"></p>
<p align="center"><sub>ISO</sub></p>
<p align="center"><img src="docs/readme/vs_confirm.png" alt="确认框：原厂和 Pro Max" width="100%"></p>
<p align="center"><sub>确认框</sub></p>

<br>
<br>

---

<br>

## Pro Max 界面

**下面都是 Pro Max 的页面，不是对比。**

### 菜单

<p align="center"><img src="docs/readme/menu.png" alt="菜单最下面的新设置和关于页" width="100%"></p>
<p align="center"><sub>左：菜单最下面是新加的设置　右：在「固件」上按 → 打开关于页</sub></p>
<p align="center"><img src="docs/readme/inline.png" alt="行内切换和选项面板" width="100%"></p>
<p align="center"><sub>左：选项少的设置在行内左右切换　右：选项多的设置在面板里选</sub></p>
<p align="center"><img src="docs/readme/more.png" alt="SET 页曝光补偿标尺和个人设定改名页" width="100%"></p>
<p align="center"><sub>左：SET 页曝光补偿，左右直接调　右：保存个人设定时改名</sub></p>

### 白平衡偏移

<p align="center"><img src="docs/readme/wb.png" alt="白平衡偏移面板" width="49%"></p>
<p align="center"><sub>带角框的色块是正在选的位置，白框是已保存的位置。冷 / 暖、绿 / 品红各 ±9 格</sub></p>

### 坏点屏蔽

<p align="center"><img src="docs/readme/pixmap.png" alt="坏点屏蔽选项和提示页" width="100%"></p>

### 回放 · 镜头

<p align="center"><img src="docs/readme/playinfo.png" alt="回放信息页" width="49%"></p>
<p align="center"><sub>回放信息页：直方图、曝光和文件信息、拍摄信息</sub></p>
<p align="center"><img src="docs/readme/playmenu.png" alt="回放时的保护和删除菜单" width="100%"></p>
<p align="center"><sub>左：回放时按 SET 保护　右：按删除键</sub></p>
<p align="center"><img src="docs/readme/lens.png" alt="手动镜头列表" width="49%"></p>
<p align="center"><sub>手动列表最后是新加的 5 支镜头</sub></p>

## 坏点屏蔽怎么用

<img src="docs/readme/pixmap.png" alt="" width="60%">

1. **盖上镜头盖**，快门转盘转到 **1/30**，主开关在 S。
2. MENU →「坏点屏蔽」→「检测坏点」→「准备好了」。相机自动拍 3 张，再检测。
3. 显示找到多少个点，菜单里显示「开启 N点」。3 张全黑的 DNG 可以删掉。

- 坏点表存在卡上（`PIXMAP.BIN`）。在相机里格式化不会丢；关机后换另一张卡，要把它一起拷过去，或者重新检测。
- 没拍成或照片不达标会提示原因，原来的表不变。
- 相机出厂的坏点表不会被改动。

## 安全原则

- 不碰快门、传感器读出和电源相关的代码。
- 不改出厂校准数据（出厂坏点表、白平衡、ISO 增益等）。
- 每个图像功能都能关掉，关掉就和原厂一样。
- 每一版都先在模拟器里测过开机、菜单、刷机和刷回原厂。

## 风险与恢复

**只要相机还能开机，就能用 SD 卡刷回原厂。**

原厂固件（徕卡官网）：[m9-1_216.upd](https://leica-camera.com/sites/default/files/m9-1_216.upd)，sha256 `c3d30d7124abe6a3674cf2095719c178454b8773b1454cb70cf54ae468024da4`

风险在于这个固件改了主控程序的代码。万一相机开不了机，就进不了 SD 卡升级，只能送修。每一版都在模拟器里测过，作者自己的 M9 也一直在用，但没法保证百分之百安全。

## 常见问题

**DNG 会被改吗？**
RAW 数据只有坏点屏蔽修掉的点会变。AWB 矫正、白平衡偏移和曝光矫正只改 DNG 里记录的白平衡和曝光值，软件里随时能改。其他功能只影响 JPG。

**拍照会变慢吗？**
动态范围优化、曝光矫正、高 ISO 降噪、高质量 JPG 和胶片模拟会让 JPG 慢一点，只拍 DNG 没有区别。

## 开发

仓库里有自制的 M9 模拟器、固件打包工具、每一步改动的源码和逆向笔记，见 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) 和 [docs/m9-plus.md](docs/m9-plus.md)。

原厂固件不放在仓库里。自己生成：把徕卡的 1.216 放到 `firmware/stock/m9-1_216.upd`，再下载 v1.4 的 `M9-2_014.UPD`，然后运行：

```bash
python3 tools/mkdata.py --from M9-2_014.UPD mods/m9-plus/mod-menu143.json   # 从发布的固件里取出改过的数据表和字体
python3 tools/m9fw.py build mods/m9-plus/mod-menu143.json -o build/M9-2_014.UPD
```

## 许可

- 本仓库的代码和文档采用 MIT 许可，见 [LICENSE](LICENSE)。
- Releases 里的升级文件包含修改过的徕卡固件。徕卡固件的版权归 Leica Camera AG 所有，这些文件只供 M9 机主自用。
- 界面字体：第 145 步起，英文和数字是 F5.6（Sora Sagano / dot colon），重音字母、西里尔字母是 Noto Sans，日文假名和汉字是 Noto Sans CJK，全部采用 SIL OFL 1.1 许可；此前第 97–143 步的英文和数字使用 LG1052，版权归原作者所有。
- Leica 和 M9 是 Leica Camera AG 的商标。本项目和徕卡公司没有任何关系。
