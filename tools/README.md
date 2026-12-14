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

## 模拟器里的单元测试

在 GDB 的 Blackfin 模拟器里跑补丁代码，和 Python 参考结果逐位比较：
[awbtest.py](awbtest.py)、[awbedgetest.py](awbedgetest.py)、[hottest.py](hottest.py)、[wbshifttest.py](wbshifttest.py)、[persisttest.py](persisttest.py)、[pixdettest.py](pixdettest.py)、[jpegq99test.py](jpegq99test.py)、[profilestest.py](profilestest.py)。

## 逆向分析

[bf547map.py](bf547map.py)、[fnctx.py](fnctx.py)、[deadcode.py](deadcode.py)、[bf561.py](bf561.py)、[luts.py](luts.py)、[ghidra/ExportListing.java](ghidra/ExportListing.java)。

## 效果预览

这些脚本要用实拍照片（`work/refset/`，不在仓库里），用来在改固件之前比较效果：
[nrsim.py](nrsim.py)、[nrprev.py](nrprev.py)、[nrnew.py](nrnew.py)、[nrchroma.py](nrchroma.py)、[nrplanes.py](nrplanes.py)、[tonesim.py](tonesim.py)、[jpegq.py](jpegq.py)、[awblib.py](awblib.py)、[pixmap.py](pixmap.py)、[lutdng.py](lutdng.py)、[lutfit.py](lutfit.py)、[lutsim.py](lutsim.py)。
