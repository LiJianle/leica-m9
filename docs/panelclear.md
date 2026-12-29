# DELETE 快调面板逐行清屏

基于第 143 步（f15f942，mod-menu143.json）。本改动只处理每次重绘都要做的黑底填充。可先用以下命令查看生成配置相对基线的三行变化（名称、补丁说明、机器码）。

```sh
diff -u mods/m9-plus/mod-menu143.json mods/m9-plus/mod-panelclear.json
```

## 实现和边界

原来的 pn_draw 调用 0x27418 填黑 320 × 240 矩形，然后调用 pd_draw（0x4782c）画面板。黑色的三个通道都是零，可以按行清零，省去逐像素调用。

* 只改 BF547 的 [0xc2120, 0xc2176)，共 86 字节，包含第 132 步留下的空位。保留函数入口、保存寄存器、栈布局和公共收尾。没有新增缓冲区或修改全局绘图函数。
* 从 0x25676c 取画布指针。仅当虚表地址为 0xfc5d8 时，对 y = 0…239 调用原厂 0x3ff7c 取 (0, y) 的地址，再调用 0xbf6b4 清零 960 字节。每行单独取址，不把行尾填充算入可见区域。
* 其他虚表仍走原矩形填充。两条路径都调用同一个 pd_draw。这里沿用原面板对有效全屏画布的要求，虚表判断本身不验证尺寸或空指针。
* 生成器检查原指令、空位、虚表方法和相关原厂函数。上游布局变化时请重新核对地址和空位。撤回时直接使用未改动的 mod-menu143.json。

## 复现

在仓库根目录按 docs/DEVELOPMENT.md 和 emu 目录说明准备原厂固件、解包文件、M9 Plus 资源、Blackfin 工具和模拟器。使用 Python 3.10+、NumPy，保留 Python 断言。两个 UPD 仅供模拟器使用。

```sh
base=mods/m9-plus/mod-menu143.json
new=mods/m9-plus/mod-panelclear.json
mkdir -p build/panelclear/before build/panelclear/after
python3 tools/panelclear.py "$base" build/panelclear/generated.json
cmp "$new" build/panelclear/generated.json
python3 tools/codecheck.py "$new"
before=build/panelclear/before/M9-1_216.UPD
after=build/panelclear/after/M9-1_216.UPD
python3 tools/m9fw.py build "$base" -o "$before"
python3 tools/m9fw.py build "$new" -o "$after"
python3 tools/panelcleartest.py "$base" "$new" "$before" "$after"
```

测试核对两份 UPD 内的 BF547 与相应配置，并检查映像差异范围。函数级测试临时跳过前景绘制，分别使用行距 320、327、325 像素和起始偏移 0、1、2 字节。第三组把相同方法表复制到不同地址以强制回退。检查可见区域、行尾、首尾保护区、栈和被调用者保存的寄存器。

完整模拟每版启动三次，掩码 0x1f、0x3e0、0xc00 覆盖全部 12 项。依次检查熄屏进入、左右切换与环绕、正反拨轮、松开后熄屏、从 INFO 进入并返回、半按退出和关机。三组分别比对 10、10、7 个稳定画面，全部逐字节相同。重绘次数分别为 11、11、9，含环绕等动作触发的重绘。

## 模拟结果

每行测试输出中的数对为本次清屏和绘制主体的累计指令数，后者包含前者。

| 计数区间 | 第 143 步 | 逐行清屏 | 减少 |
|---|---:|---:|---:|
| 单次清屏，0xc2120 到调用 pd_draw 前（旧 0xc213a，新 0xc2172） | 1,697,088 | 141,132 | 91.68% |
| 31 次绘制主体合计，0xc2120 到 0xc2176 | 56,884,335 | 8,649,668 | 84.79% |

另做了两项补充检查，未包含在上述脚本中。

* 默认面板按住 DELETE，每隔 80 模拟毫秒拨一格，四正四反重复五次，停两秒。两版都回到起始选项，画面一致。依次长按右、左、上、下各 1.3 秒，仍有响应，松开后熄屏和关机正常。
* 新版通过 panelstay127test.py 的 open、count、half 三组检查。黑屏和 INFO 进入后分别停留 2200 和 2160 模拟毫秒，拨动后 2120，再次按住后 2160，半按退出 160，均在原测试容差内。

上述计数不含 LCD 硬件刷新，也没有测量从拨轮输入到胶片生效的总时间。未做真机验证。真机需另看连续拨动时有无闪烁、残影或漏响应，松开和半按能否正常退出，以及实际拍摄是否正常。此改动不涉及胶片加载，不能据此判断死机概率。
