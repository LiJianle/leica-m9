# tools

每个脚本开头都有用法说明。改动的来龙去脉见 [docs/m9-plus.md](../docs/m9-plus.md)。

## 基础工具

| 脚本 | 用途 |
|---|---|
| [m9fw.py](m9fw.py) | 固件 `.upd` 校验、拆包、打包、对比 |
| [mkdata.py](mkdata.py) | 从原厂固件生成改过的数据表（色调表、镜头表、空坏点表） |
| [bfasm.py](bfasm.py) | 小型 Blackfin 汇编器，补丁代码都用它生成 |
| [bfdis.sh](bfdis.sh) | 反汇编固件里的一段 Blackfin 代码 |
| [m9tiff.py](m9tiff.py) | 读 DNG / JPEG 的 TIFF / EXIF 标签 |

## 每一步的补丁

每个脚本读上一步的 `mods/m9-plus/mod-menuN.json`，写出下一步。

| 步 | 脚本 | 内容 |
|---|---|---|
| 1–6 | [infopatch.py](infopatch.py)、[awbpatch.py](awbpatch.py)、[menupatch.py](menupatch.py) | INFO 页、自动白平衡细调、菜单外观 |
| 7 | [hotpatch.py](hotpatch.py) | 每张修复热点（第 25 步去掉） |
| 8、17 | [wbshift.py](wbshift.py) | 白平衡偏移 |
| 9、12 | [nrmod.py](nrmod.py) | 高感降噪 |
| 10 | [persist.py](persist.py) | 开关关机后保持 |
| 11 | [awbpatch.py](awbpatch.py) | 自动白平衡细调按图库调参 |
| 13 | [pixfix.py](pixfix.py) | 坏点屏蔽 |
| 14 | [pixdetect.py](pixdetect.py) | 机内检测坏点 |
| 15、16 | [pinfopatch.py](pinfopatch.py) | 回放信息页 |
| 18 | [tonemod.py](tonemod.py) | 暗部高光细节的色调表 |
| 19 | [fastplay.py](fastplay.py) | 回放快速预览 |
| 20 | [pixflag.py](pixflag.py) | 坏点屏蔽开关不再占用镜头编码 |
| 21 | [pixguide.py](pixguide.py) | 坏点检测引导页 |
| 22 | [lensadd.py](lensadd.py) | 镜头表加新镜头 |
| 23 | [busyfix.py](busyfix.py) | 「正在检测坏点」空按钮框 |
| 24 | [pixopts.py](pixopts.py) | 坏点屏蔽选项 |
| 25 | [hotoff.py](hotoff.py) | 去掉每张修复热点 |
| 26 | [i18n.py](i18n.py) | 英文文字 |
| 27 | [pgfix.py](pgfix.py) | 原厂确认框按钮变空白 |
| 28 | [textfix.py](textfix.py) | 英文菜单文字太长 |
| 29 | [fastalways.py](fastalways.py) | 回放快速预览固定开启 |
| 30 | [jpegq99.py](jpegq99.py) | JPEG 高画质 |
| 31 | [infocells.py](infocells.py) | INFO 页三格自定义 |
| 32 | [profiles.py](profiles.py) | 设置跟着个人设定 |
| 33 | [awbedge.py](awbedge.py) | 自动白平衡灰边缘估计 |
| 34 | [isogrid.py](isogrid.py) | ISO 网格居中 |
| 35–38 | [pixdark.py](pixdark.py)、[pixcount.py](pixcount.py)、[pixiso.py](pixiso.py)、[pixfloor.py](pixfloor.py) | 坏点检测改进 |
| 39 | [infoen.py](infoen.py) | INFO 页英文标题 |
| 40 | [jpegest.py](jpegest.py) | JPEG 高画质的剩余张数估算 |
| 41 | [msgstyle.py](msgstyle.py) | 提示框卡片样式 |
| 42 | [tone42.py](tone42.py) | 暗部高光细节曲线重做：峰值靠近黑白、和中间调柔和过渡 |
| 43 | [thumbtone.py](thumbtone.py) | 小预览图（回看、JPEG 缩略图、DNG 预览）和 DNG 回放也套暗部高光细节 |
| 44 | [autotone.py](autotone.py) | 暗部高光细节「开启 2x」按场景自动调强度（测光格明暗差 + 曝光亮度） |
| 45 | [filmmenu.py](filmmenu.py) | 胶片模拟：菜单两个子页、INFO 卡片、设置保存，总装 |
| 45 | [filmlook.py](filmlook.py) | 仿色：图像芯片用的矩阵和色调表（参数在 filmlooks.json） |
| 45 | [filmfx.py](filmfx.py) | 胶片颗粒、日期印 |
| 47 | [playjpg.py](playjpg.py) | DNG+JPG 回放显示 JPG、日期印修复、INFO 三张卡片都能选 |
| 48 | [thumbpair.py](thumbpair.py) | 缩略图逐像素选仿色矩阵，颜色和 JPG 一致；改名 Vision3 250D |
| 49 | [lookfix.py](lookfix.py) | 仿色的颜色修正表（JPG 和缩略图），新增 5207（数据在 filmlooks49.json） |
| 50 | [tone50.py](tone50.py) | 暗部高光细节把最暗的一档也打开（开启 = 轻，开启 2x = 强） |
| 51 | [hlrec.py](hlrec.py) | 高光重建：图像芯片的白平衡函数重写，缩略图同步（测试 hlrectest.py） |
| 52 | [grainiso.py](grainiso.py) | 胶片颗粒随 ISO 减弱；仿色 Vision3 250D 改名 5207+ |
| 55 | [unzoom.py](unzoom.py) | 开着仿色时，没存完的照片一直显示小图（放大时是放大的小图） |
| 57 | [lookorder.py](lookorder.py) | 仿色菜单顺序；INFO 页红竖线加粗 |
| 58 | [aafont.py](aafont.py) | 所有页面换平滑字体（思源黑体、Liberation Sans） |
| 59 | [looklat.py](looklat.py) | 仿色也加宽容度 |
| 60 | [look500.py](look500.py) | 500T 的颜色修正表（数据在 filmlooks60.json） |
| 61 | [menuleft.py](menuleft.py) | 子页里按左键返回 |
| 62 | [look800.py](look800.py) | 800T（带红晕，数据在 filmlooks62.json）、仿色顺序、颗粒 × 0.85（测试 look800test.py） |
| 63 | [infosize.py](infosize.py) | INFO 页下面三张卡片文字一样大 |
| 64 | [halo.py](halo.py) | 800T 的红晕重做：柔和、没有边界和台阶（测试 look800test.py） |
| 65 | [valright.py](valright.py) | 设置里右侧的值右对齐 |
| 66 | [infoalign.py](infoalign.py) | INFO 页只修对齐，自定义页去掉「只看」 |
| 67 | [setpage.py](setpage.py) | INFO 卡片调值循环、去掉 500T、固件说明页、SET 页曝光补偿刻度尺和图标（[seticons.py](seticons.py)） |
| 68 | [rename68.py](rename68.py) | 设置名称改得更专业（AWB 增强、动态范围优化 关闭 / 标准 / 增强、INFO 页布局、JPEG 超精细、高 ISO 降噪、胶片风格、颗粒效果 弱 / 中 / 强、日期水印），平滑字体重新生成 |
| 69 | [infomore.py](infomore.py) | INFO 下面三格加上 动态范围优化、AWB 增强、高 ISO 降噪、JPEG 超精细 |
| 70 | [boxgrid.py](boxgrid.py) | 确认框和提示框：四边 2 像素、间隔 4 像素，标题栏 / 卡片 / 按钮三层明暗 |
| 71 | [tone71.py](tone71.py)、[tone71test.py](tone71test.py) | 动态范围优化「增强」：黑和高光同标准，按暗部面积定强度 |
| 72 | [look72.py](look72.py) | 5207+ 暗半档 |
| 73 | [nostv.py](nostv.py) | 去掉胶片风格 STV MCY，存着的读成 5207 |
| 74 | [tone74.py](tone74.py) | 标准：最暗处少提一半、高光回原厂；增强：在标准上多提中间暗部一点 |
| 75 | [tone75.py](tone75.py)、[tone75test.py](tone75test.py) | 标准也按暗部面积自动变（0–4 档），增强 = 标准 + 一点 |
| 76 | [look76.py](look76.py) | 5207 亮半档 |
| 77 | [tone77.py](tone77.py) | 标准 / 增强整体减到 65 %（暗部不那么灰） |
| 78 | [hlknee78.py](hlknee78.py) | 高光重建压得少一些（0.6 倍白色起，1.5 倍压到白色），仿色表跟着重算 |
| 79 | [look79.py](look79.py) | 5207 再暗 0.2 档，800T 亮 0.3 档 |
| 80 | [no5207p.py](no5207p.py) | 去掉胶片风格 5207+（存着的读成 5207） |
| 81 | [look81.py](look81.py) | 800T 换成滤镜 500T 的颜色，名字和红晕不变 |
| 82 | [tone82.py](tone82.py)、[tone82test.py](tone82test.py) | 动态范围优化的档位看暗部和亮部（只有暗部的画面提得少），最高档更强，增强暗部再加 8 % |
| 83 | [inforing83.py](inforing83.py)、[rename83.py](rename83.py)、[infowheel83.py](infowheel83.py) | INFO 卡片调值到头就停，滚轮三行间距统一、中间一行大字；高质量 JPG 等改名，INFO 卡片去掉高 ISO 降噪和高质量 JPG |
| 84 | [setkeys84.py](setkeys84.py) | SET 页曝光补偿选中就显示刻度尺，← / → 直接调并保存；MENU / SET 里 → 进入子页或打开选项 |
| 85 | [keyage85.py](keyage85.py)、[isocenter85.py](isocenter85.py) | 快速按上下不再丢键（上下键在队列里等 2 秒内都处理）；回放顶栏 ISO 居中 |
| 86 | [infowheel86.py](infowheel86.py)、[profright86.py](profright86.py)、[protstyle86.py](protstyle86.py)、[pnstyle86.py](pnstyle86.py) | INFO 卡片选中时当前值不动；右对齐不算末尾空格；回放保护菜单、个人设定改名页换成我们的样式 |
| 87 | [protstyle86.py](protstyle86.py)（改了放代码的位置）、[deadcode.py](deadcode.py)、[m9fw.py](m9fw.py)、[codecheck.py](codecheck.py) | 修复第 86 步拍完照花屏：保护菜单代码挪出 JPEG 编码要用的 0x84e04；找空位和打包时都检查 L1 代码里的调用；codecheck.py 静态检查我们加的代码：寄存器保存、出入栈配平 |
| 88 | [exiflens.py](exiflens.py)、[exiflenstest.py](exiflenstest.py) | JPEG / DNG 写入标准 EXIF 镜头制造商（0xA433 Leica）与镜头型号（0xA434，无 Leica 前缀）；模拟器测试 136 组（另加高位编码 2 组）EXIF 序列化并做基线逐字节对比 |
| 89 | [halofast89.py](halofast89.py) | 红晕插值跳过：相等端点直接取值、无贡献绿色跳过混合（测试 speedtest.py / look800test.py） |
| 90 | [pixfast90.py](pixfast90.py) | 颗粒并行、色彩查表 4x2 分组、中性色度块跳过变换量化 |
| 91 | [jpegfast91.py](jpegfast91.py) | JPEG 量化分组找末项 |
| 92 | [dctfast92.py](dctfast92.py)、[speedtest.py](speedtest.py) | 8 位展开与 DCT 第一遍行变换融合；speedtest 比较各步输出字节与模拟指令数 |
| 93 | [hufffast93.py](hufffast93.py) | JPEG 霍夫曼 AC 熵编码加速（入口读 state、EOB 改走 writer） |
| 94 | [haloadapt94.py](haloadapt94.py)、[haloadapt94test.py](haloadapt94test.py) | 800T 红晕暗调自适应：全图暗调增益 + ±6 环形八点局部高反差门控，亮调与第 93 步逐字节一致 |

## 模拟器里的单元测试

在 GDB 的 Blackfin 模拟器里跑补丁代码，和 Python 参考结果逐位比较：
[awbtest.py](awbtest.py)、[awbedgetest.py](awbedgetest.py)、[hottest.py](hottest.py)、[wbshifttest.py](wbshifttest.py)、[persisttest.py](persisttest.py)、[pixdettest.py](pixdettest.py)、[jpegq99test.py](jpegq99test.py)、[profilestest.py](profilestest.py)、[autotonetest.py](autotonetest.py)、[filmfxtest.py](filmfxtest.py)、[filmmenutest.py](filmmenutest.py)、[thumbpairtest.py](thumbpairtest.py)、[lookfixtest.py](lookfixtest.py)（缩略图和 JPG 逐像素对比）。[jpegencodetest.py](jpegencodetest.py) 用原厂 JPG 编码器编一整张图，检查颗粒和日期印。[playcolortest.py](playcolortest.py) 比较回放小图和成品图的颜色（要用参考照片）。改过 `LUTS` 文件后必须跑 [dualouttest.py](dualouttest.py)（右半边校正表要和原厂一致）。

## 逆向分析

[bf547map.py](bf547map.py)、[fnctx.py](fnctx.py)、[deadcode.py](deadcode.py)、[bf561.py](bf561.py)、[luts.py](luts.py)、[ghidra/ExportListing.java](ghidra/ExportListing.java)。

## 效果预览

这些脚本要用实拍照片（`work/refset/`，不在仓库里），用来在改固件之前比较效果：
[nrsim.py](nrsim.py)、[nrprev.py](nrprev.py)、[nrnew.py](nrnew.py)、[nrchroma.py](nrchroma.py)、[nrplanes.py](nrplanes.py)、[tonesim.py](tonesim.py)、[jpegq.py](jpegq.py)、[awblib.py](awblib.py)、[pixmap.py](pixmap.py)、[lutdng.py](lutdng.py)、[lutfit.py](lutfit.py)、[lutsim.py](lutsim.py)。
