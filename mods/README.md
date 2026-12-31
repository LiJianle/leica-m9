# mods

每个 `.json` 描述一个改版：基于哪份原厂固件、改哪些文字、替换哪些文件、打哪些补丁。格式见 [docs/DEVELOPMENT.md](../docs/DEVELOPMENT.md#modjson-格式)，用 `python3 tools/m9fw.py build <json> -o <输出.UPD>` 生成升级文件。

## m9-plus（Leica M9 Pro Max）

| 文件 | 说明 |
|---|---|
| `m9-plus/mod-menu145.json` | **多语言 + 开源字体 PR**：第 144 步八语言译文 + 第 145 步 F5.6 / Noto Sans 字库（先跑 `tools/getfonts.py` 和 `tools/openfont.py`） |
| `m9-plus/mod-menu144.json` | 第 143 步 + 八语言译文，无需额外字体即可打包 |
| `m9-plus/mod-menu141.json` | **当前发布版**（v1.4 = 第 141 步） |
| `m9-plus/mod-menu87.json` | v1.3 = 第 87 步 |
| `m9-plus/mod-menu88.json` | v1.3 + EXIF 镜头型号（合并的 PR #4，RyanYuFish） |
| `m9-plus/mod-menu89.json` … `mod-menu139.json`、`mod-menu88probe.json` | v1.3 到 v1.4 之间的每一步，对应 [docs/m9-plus.md](../docs/m9-plus.md) 第 89–139 步 |
| `m9-plus/mod-pr5-89.json` … `mod-pr5-93.json`、`mod-pr7-94.json` | 合并的 PR #5（加速）和 PR #7（800T 红晕），作者 ZexinLiu725。原来叫 `mod-menu89–94.json`，和上面的步骤重号，所以改名；移植到第 110 步和第 124 步 |
| `m9-plus/mod-menu41.json` | v1.2 = 第 41 步 |
| `m9-plus/mod-menu1.json` … `mod-menu86.json` | 每一步的中间版本，对应 [docs/m9-plus.md](../docs/m9-plus.md) 里的第 N 步，生成脚本见 [tools/README.md](../tools/README.md)。第 45 版（文件已删）和第 86 版有严重问题，不要用 |
| `m9-plus/mod.json`、`mod-v2.json`、`mod-x1/2/3.json` | 早期测试版 v2 / v3（2026-12-10） |

`LUTS-*`、`LENS-*`、`GAINMAP-*` 是改过的徕卡数据表，`FONT*` 是改过的字库，都不在仓库里。第 64 步以前的数据表用 `python3 tools/mkdata.py` 从原厂固件生成；发布版要用的全部文件，用 `python3 tools/mkdata.py --from 发布的.UPD mod-menuN.json` 从发布的固件里取。

## 第一次上机测试用的小改版

只改翻译表，用来确认相机接受自制的升级文件，见 [docs/DEVELOPMENT.md](../docs/DEVELOPMENT.md#真机验证记录)。

- `zh-tw-typo`：修正繁体错字「相繼」→「相機」。
- `first-test`：在上面的基础上，简体主菜单「高级」改为「过片」。
- `text-grow`：译文变长，测试 GUI 资源整体后移。
- `tone-detail`：只换色调表的测试版（[docs/shadow-recovery.md](../docs/shadow-recovery.md)）。
