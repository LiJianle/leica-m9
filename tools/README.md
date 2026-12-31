# tools

每个脚本开头都有用法说明。改动的来龙去脉见 [docs/m9-plus.md](../docs/m9-plus.md)。

## 基础工具

| 脚本 | 用途 |
|---|---|
| [m9fw.py](m9fw.py) | 固件 `.upd` 校验、拆包、打包、对比 |
| [getfonts.py](getfonts.py) | 下载 F5.6 / Noto Sans / Noto Sans CJK 开源字库到 `work/fonts/`（SIL OFL 1.1） |
| [mkdata.py](mkdata.py) | 从原厂固件生成改过的数据表（色调表、镜头表、空坏点表） |
| [bfasm.py](bfasm.py) | 小型 Blackfin 汇编器，补丁代码都用它生成 |
| [bfdis.sh](bfdis.sh) | 反汇编固件里的一段 Blackfin 代码 |
| [m9tiff.py](m9tiff.py) | 读 DNG / JPEG 的 TIFF / EXIF 标签 |

## 每一步的补丁

每个脚本读上一步的 `mods/m9-plus/mod-menuN.json`，写出下一步。第 15 步起都能重新生成出和存着的完全一样的文件；第 1–14 步的脚本后来改过，以存着的 `mod-menu1–14.json` 为准。少数步骤不是接在前一个编号后面：15 接 13，16 接 14，46 接 44，52 接 50，55 接 52，87 接 85，89 接 88probe。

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
| 46 | [filmlook.py](filmlook.py) 等 | 修正第 45 步盖掉权重表（每张照片右半边噪点）；第 45 版不要用 |
| 47 | [playjpg.py](playjpg.py) | DNG+JPG 回放显示 JPG、日期印修复、INFO 三张卡片都能选 |
| 48 | [thumbpair.py](thumbpair.py) | 缩略图逐像素选仿色矩阵，颜色和 JPG 一致；改名 Vision3 250D |
| 49 | [lookfix.py](lookfix.py) | 仿色的颜色修正表（JPG 和缩略图），新增 5207（数据在 filmlooks49.json） |
| 50 | [tone50.py](tone50.py) | 暗部高光细节把最暗的一档也打开（开启 = 轻，开启 2x = 强） |
| 51 | [hlrec.py](hlrec.py) | 高光重建：图像芯片的白平衡函数重写，缩略图同步（测试 hlrectest.py） |
| 52 | [grainiso.py](grainiso.py) | 胶片颗粒随 ISO 减弱；仿色 Vision3 250D 改名 5207+ |
| 53、55 | [unzoom.py](unzoom.py) | 开着仿色时，没存完的照片一直显示小图（放大时是放大的小图）；第 53 步的做法没生效，第 55 步重做 |
| 56 | [hlrec.py](hlrec.py) | 第 55 步加上第 51 步的高光重建 |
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
| 88（PR #4，公开） | [exiflens.py](exiflens.py)、[exiflenstest.py](exiflenstest.py) | JPEG / DNG 写入标准 EXIF 镜头制造商（0xA433 Leica）与镜头型号（0xA434，无 Leica 前缀）；模拟器测试 136 组（另加高位编码 2 组）EXIF 序列化并做基线逐字节对比 |
| 88（本地） | [swprobe88.py](swprobe88.py) | 测试版：INFO 页角落显示开关位置（发布前去掉） |
| 89 | [cmode89.py](cmode89.py) | C 档 = 专门的个人设定（存在卡上 \\CMODE.BIN），拨到 C 载入、拨回 S 恢复 |
| 90 | [wbs90.py](wbs90.py) | 白平衡偏移面板：圆头粗线 + 选中点的颜色色块和对焦角标 |
| 91 | [remeter91.py](remeter91.py)、[remeter91model.py](remeter91model.py)、[remeter91test.py](remeter91test.py) | 二次测光（DNG 基准曝光部分），最多 ±1.5 档（规则后来改过，见第 101、108、112 步） |
| 92 | [xpanel92.py](xpanel92.py) | 按住 DELETE 出十字快调面板 |
| 93 | [infoprof93.py](infoprof93.py) | INFO 卡片可选「个人设定」：在个人设定 1–4 之间切换 |
| 94 | [exiflens94.py](exiflens94.py) | 移植 PR #4（RyanYuFish，公开仓库第 88 步）：JPEG / DNG 写入 EXIF 镜头制造商和型号 |
| 95 | [fix95.py](fix95.py) | 去掉开关测试文字；DELETE 面板不再看 INFO 页位置（开机后第一次按 DELETE 出原厂 INFO 页） |
| 96 | [sw96.py](sw96.py) | C 档跟着主开关马上切换：亮屏每 0.5 秒、黑屏半按时用 32 号命令读快门控制器的开关；固件页临时显示读数 |
| 97 | [lgfont97.py](lgfont97.py) | 英文和数字改用 LG1052（用户的字体文件，不进仓库），中文和字宽不变 |
| 98 | [fix98.py](fix98.py) | DELETE 面板开机花屏修复、面板当前值改画 30 px 大字（不再放大）、LG1052 字宽 |
| 99 | [hlfast99.py](hlfast99.py) | 高光重建提速：离过曝远的像素直接走原厂快路，输出逐位不变（测试 [hlfast99test.py](hlfast99test.py)） |
| 100 | [quick100.py](quick100.py) | MENU「快捷操作」页：INFO 页布局、C 档开关、存为 C 档、DELETE 面板开关和面板显示哪些项目；黑屏按 DELETE 不再透出原厂 INFO 页 |
| 101 | [remeter101.py](remeter101.py) | 二次测光更准：量到的亮度和成片一致，正常照片不动，暗的最多提亮 2 档（只改 DNG；上限第 108 步改为 1.2 档，JPG 第 112 步加上；测试 [remeter91test.py](remeter91test.py)） |
| 102 | [awbday102.py](awbday102.py) | AWB 增强按现场亮度限制色温，白天不再校正过头（测试 [awbday102test.py](awbday102test.py)） |
| 103 | [tone103.py](tone103.py) | 动态范围优化的档位按相机真实的测光格重新定（测试 [tone82test.py](tone82test.py)） |
| 104 | [local104.py](local104.py) | 动态范围优化「增强」按区域提亮暗部，颜色和黑色保住，只对 JPG（测试 [local104test.py](local104test.py)） |
| 105 | [awbsun105.py](awbsun105.py) | AWB 增强白天最低色温 5000 → 4400 K，下午的太阳不再偏黄（测试同 102） |
| 106 | [chroma106.py](chroma106.py) | 按区域提亮时颜色以 127.5 为中心放大，很暗的地方不再偏绿（测试同 104） |
| 107 | [awbwarm107.py](awbwarm107.py) | AWB 增强在白天不比原厂偏冷，绿紫倾向按原厂（测试同 102） |
| 108 | [remeter108.py](remeter108.py) | 二次测光提亮收敛：亮部上限 28 %，最多 1.2 档（测试同 91） |
| 109 | [awbcap109.py](awbcap109.py) | AWB 增强的校正有上限：最多冷 12、暖 20 mired，绿紫只调一半（测试同 102） |
| 110 | [speed110.py](speed110.py) | JPG 编码提速，结果逐字节不变（GitHub PR #5，作者 ZexinLiu725；测试 [speed110test.py](speed110test.py)）。PR 自己的脚本是 [halofast89.py](halofast89.py)、[pixfast90.py](pixfast90.py)、[jpegfast91.py](jpegfast91.py)、[dctfast92.py](dctfast92.py)、[hufffast93.py](hufffast93.py)、[speedtest.py](speedtest.py)，编号按公开版 |
| 111 | [cfix111.py](cfix111.py) | C 档真正跟着主开关（第 96 步把 C 和自拍认反了）；存为 C 档直接保存并提示；DELETE 面板项目收进子页（测试：uitest 的 cswitch、csave） |
| 112 | [remjpg112.py](remjpg112.py) | 二次测光也改 JPG 和小预览图，在图像芯片的白平衡一步按原始数据调；负补偿的照片最多 1 档（测试 [remjpg112test.py](remjpg112test.py)） |
| 113 | [notice113.py](notice113.py) | 保存 C 档的提示 3 秒，4 秒内不会重复保存；新名字（测试：uitest 的 csave） |
| 114 | [ckeep114.py](ckeep114.py) | 拨在 C 时存进相机的始终是 S 的设置；在 C 上重设，S 也恢复出厂（测试 [ckeeptest.py](ckeeptest.py)） |
| 115 | [safe115.py](safe115.py) | 换卡、格式化、写卡失败时坏点表和 C 档不丢；坏点屏蔽不会自己关；退出速写后拨在 C 就切到 C 档（测试 [safe115test.py](safe115test.py)） |
| 116 | [awbname116.py](awbname116.py) | 「AWB 增强」改名为「AWB 矫正」，字库补上这两个字 |
| 117 | [xpanel117.py](xpanel117.py) | DELETE 面板换成点阵样式；面板里的镜头能换了。点阵字和图标在 [dotfont117.py](dotfont117.py)（测试 [panel117test.py](panel117test.py)） |
| 118 | [swprof118.py](swprof118.py) | C 档和自拍档各用一套个人设定（1–4，或自己的 5 / 6）（测试 [swproftest.py](swproftest.py)） |
| 119 | [menu119.py](menu119.py) | 只有开关的项目按一下就切换；二次测光移进画质设置；几处名字和提示改清楚；连着拨轮不丢（测试 [menu119test.py](menu119test.py)） |
| 120 | [contrast120.py](contrast120.py) | 反差「低」「中低」恢复原厂曲线（测试 [tone82test.py](tone82test.py)） |
| 121 | [nrall121.py](nrall121.py) | 锐度「中高」恢复原厂，高 ISO 降噪在每一档锐度都有效（测试 [nrall121test.py](nrall121test.py)） |
| 122 | [autoshot122.py](autoshot122.py) | 检测坏点：盖上镜头盖按「准备好了」，相机自己拍三张再检测（测试 [autoshot122test.py](autoshot122test.py)） |
| 123 | [ownshots123.py](ownshots123.py) | 检测坏点只用刚自动拍的三张，不再到卡上找：卡里有别的相机的文件夹也能成功（测试 [autoshot122test.py](autoshot122test.py) `--only used`） |
| 124 | [haloadapt124.py](haloadapt124.py) | 800T：暗场景里没有过曝的小灯也有红晕（思路来自 GitHub PR #7，作者 ZexinLiu725；测试 [haloadapt124test.py](haloadapt124test.py)）。PR 自己的脚本是 [haloadapt94.py](haloadapt94.py)、[haloadapt94test.py](haloadapt94test.py) |
| 125 | [pixfresh125.py](pixfresh125.py) | 检测坏点：自动拍的三张不按旧坏点表修点，忽略较弱的点（测试 [autoshot122test.py](autoshot122test.py) `--only on`） |
| 126 | [panel126.py](panel126.py) | DELETE 面板：功能名居中放大，两侧略小，底部红点表示第几个功能。字形在 [panelfont126.py](panelfont126.py)（测试 [panel117test.py](panel117test.py)） |
| 127 | [panelstay127.py](panelstay127.py) | DELETE 面板松手后停留 2 秒，和 ISO 页面一样（测试 [panelstay127test.py](panelstay127test.py)） |
| 128 | [quickgroup128.py](quickgroup128.py) | 快捷操作页：DELETE 移到 INFO 下面，C 档和自拍档四行连成一块；选档位不弹提示（测试 [quickgroup128test.py](quickgroup128test.py)） |
| 129 | [panel3_129.py](panel3_129.py) | DELETE 面板只留 3 个功能，两侧写功能名，去掉圆点；设置页改成 3 个位置，SET 弹出小菜单，红点表示已选用（字形 [panelfont129.py](panelfont129.py)，测试 [panel3test.py](panel3test.py)） |
| 130 | [cown130.py](cown130.py) | C 档和自拍档各一行：关闭 / 使用当前配置 / 个人设定 1–4，选「使用当前配置」就存一次并提示（测试 [swproftest.py](swproftest.py)、[quickgroup128test.py](quickgroup128test.py)） |
| 131 | [updown131.py](updown131.py) | DELETE 面板和 INFO 卡片：曝光补偿、ISO 等有大小的设置，大的在上面，向上键变大 |
| 132 | [panelpick132.py](panelpick132.py) | DELETE 面板的设置页改成一页：上面开关，下面 12 个功能直接点选，最多 5 个；面板 4–5 个功能时有小点，去掉右上角的数字，文字按笔画居中（测试 [pick132test.py](pick132test.py)） |
| 133 | [lensroom133.py](lensroom133.py) | DNG、JPG 的 EXIF 目录给镜头品牌和型号多留两格（第 94 步的毛病；测试 [captest.py](captest.py) 查每张照片的文件头） |
| 134 | [saveformat134.py](saveformat134.py) | 「压缩格式」改叫「保存格式」 |
| 135 | [panelname135.py](panelname135.py) | DELETE 面板的名字缩小约 10 %、往下 5 px；中文点阵大字按同一条中线对齐 |
| 136 | [backlit136.py](backlit136.py) | 二次测光补逆光：天空亮、其余暗的照片，JPG 只提亮暗部（测试 [backlit136test.py](backlit136test.py)） |
| 137 | [expfix137.py](expfix137.py) | 「二次测光」改叫「曝光矫正」，INFO 卡片和 DELETE 面板里换掉「分辨率」（测试 [expfix137test.py](expfix137test.py)） |
| 138 | [panelicon138.py](panelicon138.py) | DELETE 面板的标题前加图标，一起居中 |
| 139 | [oneshot139.py](oneshot139.py) | C 档用个人设定时，按一下只拍一张；关闭 = 原厂连拍（测试 [oneshot139test.py](oneshot139test.py)） |
| 140 | [pinfofit140.py](pinfofit140.py) | 回放信息页的文字不再缺最后一个词（测试 [pinfofit140test.py](pinfofit140test.py)） |
| 141 | [recall141.py](recall141.py) | DELETE 面板重新打开时停在上次的功能，关机再开也记得（测试 [recall141test.py](recall141test.py)） |
| 142 | [mailbox142.py](mailbox142.py) | 快速切换个人设定不再死机：消息信箱满时归还消息块，相机忙不过来时先不切（测试 [mailbox142test.py](mailbox142test.py)） |
| 143 | [stubs143.py](stubs143.py) | 长按方向键不再死机：第 118、100 步盖住的两个原厂小函数改为跳到相同的另一个（测试 [hold143test.py](hold143test.py)） |
| 144 | [i18n8.py](i18n8.py) | 新增的 91 条界面文字补齐八种相机语言（译文在 [i18n8.json](i18n8.json)；`trans_pack: 1` 紧凑翻译池） |
| 145 | [openfont.py](openfont.py) | 全开源字体：F5.6 拉丁 + Noto Sans 重音/西里尔 + Noto Sans CJK 假名/汉字，拉丁字距收紧（先跑 `getfonts.py`） |

## 整版测试

`python3 tools/alltests.py <版本号>`：一条命令跑完全部，约 20 分钟（加 `--quick` 不跑升级；`--only 名字` 只跑几项）。规则见 [safety-checklist.md](../docs/safety-checklist.md)「每版必跑」。

- [captest.py](captest.py)：在模拟器里拿一张 DNG 当场景拍照，核对 DNG、JPG、小预览图、拍后回放和二次测光
- [uitest.py](uitest.py)：在模拟器里自动按键、截图、判断对错，可和上一版的截图比较；底层是 [emudrive.py](emudrive.py)
- [upgradetest.py](upgradetest.py)：模拟卡上升级，逐个分区比对
- [ckeeptest.py](ckeeptest.py)：S 和 C 两套设置来回切换、关机、拔电池、重设，逐项比较
- [panel117test.py](panel117test.py)：DELETE 面板的每一档，和按字库画出来的图逐个像素比
- [panelstay127test.py](panelstay127test.py)：DELETE 面板和 ISO 页面松手后各停多久
- [quickgroup128test.py](quickgroup128test.py)：快捷操作页的分组和按键、选档位不弹提示、写卡失败要提示
- [panel3test.py](panel3test.py)：DELETE 面板的 3 个功能、设置页和小菜单的每个按键、旧设置怎么过渡
- [pick132test.py](pick132test.py)：第 132 步起 DELETE 面板的设置页（点选 1–5 个功能）和面板
- [swproftest.py](swproftest.py)：C 档和自拍档换设定、保存、关机、换卡、重设，逐项读相机里的设置
- [autoshot122test.py](autoshot122test.py)：检测坏点自动拍三张：张数、ISO、坏点表，转盘和开关不对、控制器拒绝、没有卡、拍的时候乱按
- [menu119test.py](menu119test.py)：连着拨轮、五种语言的用词、画质设置的开关关机后还在、INFO 卡片的名字宽度
- [safe115test.py](safe115test.py)：开机换卡、格式化、写卡失败、退出速写后，坏点表和 C 档还在不在
- [covercheck.py](covercheck.py)：新代码里哪些分支没跑到；确认过的写在 [cover-known.txt](cover-known.txt)

## 模拟器里的单元测试

在 GDB 的 Blackfin 模拟器里跑补丁代码，和 Python 参考结果逐位比较：
[awbtest.py](awbtest.py)、[awbedgetest.py](awbedgetest.py)、[hottest.py](hottest.py)、[wbshifttest.py](wbshifttest.py)、[persisttest.py](persisttest.py)、[pixdettest.py](pixdettest.py)、[jpegq99test.py](jpegq99test.py)、[profilestest.py](profilestest.py)、[autotonetest.py](autotonetest.py)、[filmfxtest.py](filmfxtest.py)、[filmmenutest.py](filmmenutest.py)、[thumbpairtest.py](thumbpairtest.py)、[lookfixtest.py](lookfixtest.py)（缩略图和 JPG 逐像素对比）。[jpegencodetest.py](jpegencodetest.py) 用原厂 JPG 编码器编一整张图，检查颗粒和日期印。[playcolortest.py](playcolortest.py) 比较回放小图和成品图的颜色（要用参考照片）。改过 `LUTS` 文件后必须跑 [dualouttest.py](dualouttest.py)（右半边校正表要和原厂一致）。

只对应某一步、不在整版测试里的：awbtest（第 11 步）、awbedgetest（33）、hottest（7）、persisttest（10–14）、profilestest（32）、autotonetest（44）、filmfxtest（45、46）、tone71test（71）、tone75test（75）、pixdettest（14 起，改坏点检测时跑）、speedtest（PR #5）。改到对应的代码时单独跑。

## 逆向分析

[bf547map.py](bf547map.py)、[fnctx.py](fnctx.py)、[deadcode.py](deadcode.py)、[freespace.py](freespace.py)（某一版还剩哪些空位）、[bf561.py](bf561.py)、[luts.py](luts.py)、[ghidra/ExportListing.java](ghidra/ExportListing.java)。

## 效果预览

这些脚本要用实拍照片（`work/refset/`，不在仓库里），用来在改固件之前比较效果：
[nrsim.py](nrsim.py)、[nrprev.py](nrprev.py)、[nrnew.py](nrnew.py)、[nrchroma.py](nrchroma.py)、[nrplanes.py](nrplanes.py)、[tonesim.py](tonesim.py)、[jpegq.py](jpegq.py)、[awblib.py](awblib.py)、[pixmap.py](pixmap.py)、[lutdng.py](lutdng.py)、[lutfit.py](lutfit.py)、[lutsim.py](lutsim.py)、[thumbcheck.py](thumbcheck.py)。
