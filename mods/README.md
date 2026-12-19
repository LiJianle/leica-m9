# mods

每个 `.json` 描述一个改版：基于哪份原厂固件、改哪些文字、替换哪些文件、打哪些补丁。格式见 [docs/DEVELOPMENT.md](../docs/DEVELOPMENT.md#modjson-格式)，用 `python3 tools/m9fw.py build <json> -o <输出.UPD>` 生成升级文件。

## m9-plus（Leica M9 Pro Max）

| 文件 | 说明 |
|---|---|
| `m9-plus/mod-menu87.json` | **当前发布版**（v1.3 = 第 87 步） |
| `m9-plus/mod-menu41.json` | v1.2 = 第 41 步 |
| `m9-plus/mod-menu1.json` … `mod-menu86.json` | 每一步的中间版本，对应 [docs/m9-plus.md](../docs/m9-plus.md) 里的第 N 步，生成脚本见 [tools/README.md](../tools/README.md)。第 45 版和第 86 版有严重问题，不要用 |
| `m9-plus/mod.json`、`mod-v2.json`、`mod-x1/2/3.json` | 早期测试版 v2 / v3（2026-12-10） |

`LUTS-*`（第 42 步起用 `LUTS-t42`）、`LENS-*`、`GAINMAP-*` 是改过的徕卡数据表，不在仓库里，运行 `python3 tools/mkdata.py` 从原厂固件生成。

## 第一次上机测试用的小改版

只改翻译表，用来确认相机接受自制的升级文件，见 [docs/DEVELOPMENT.md](../docs/DEVELOPMENT.md#真机验证记录)。

- `zh-tw-typo`：修正繁体错字「相繼」→「相機」。
- `first-test`：在上面的基础上，简体主菜单「高级」改为「过片」。
- `text-grow`：译文变长，测试 GUI 资源整体后移。
- `tone-detail`：只换色调表的测试版（[docs/shadow-recovery.md](../docs/shadow-recovery.md)）。
