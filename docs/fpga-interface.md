# FPGA 接口（Xilinx Spartan-3A XC3S200A）

FPGA 负责传感器时序和读出（KAF-18500 CCD 的驱动与采样）。它的内部逻辑是硬件电路，无法反汇编——但 BF547 主程序怎么控制它、读它，已经从代码里完整提取出来了。**这就是我们能掌握的全部 FPGA 接口**；安全规则"不碰传感器读出/时序"对应的就是不要动这些寄存器的写入。

## 1. 硬件

- 型号：Xilinx Spartan-3A XC3S200A-FT256
- 设计名：P864_Top，综合时间 2011-07-11
- 比特流文件：开头是一段 ID-ROM 文本头，真正的比特流从偏移 0x294 开始
- 存放位置：主闪存的 `fpga` 分区
- 加载：`fpga_load_bitstream`（0x69f74，调试命令 `fpgaload`）通过 SPI 把比特流配置进去——拉 PROG_B（PA13 / 端口 G），等 DONE 脚（`fpga_wait_ready_pin` 0x687e0 轮询 PORTG），超时报错

## 2. 寄存器访问方式

所有控制寄存器都是 16 位，映射在 Blackfin 异步存储区：

```
地址 = 0x24000000 + 2 * 寄存器号
```

统一通过 5 个带锁的访问函数（这是唯一正常路径）：

| 函数 | 地址 | 作用 |
|---|---|---|
| `fpga_reg_read` | 0x69d38 | 读一个 16 位寄存器 |
| `fpga_reg_write` | 0x69cf8 | 写一个 16 位寄存器 |
| `fpga_reg_write_burst` | 0x69d78 | 往同一个寄存器连续写一串字（填表） |
| `fpga_reg_set_bits` | 0x69dcc | 读-改-写，置位 |
| `fpga_reg_clear_bits` | 0x69e20 | 读-改-写，清位 |

调试命令 `fw` / `fr`（`shell_cmd_fw`）可以任意读写 FPGA 寄存器——危险，属于调试通道。

全程序里直接写 `0x2400xxxx` 地址（绕过访问函数）的只有一处：0x3cc5a，往偏移 0x1000（寄存器号 0x800）连续写 960 个字。（更正：0x3cc5a 是 DMA 的**源地址**，也就是从 FPGA 的预览 / 统计窗口**读**，不是写，见 [awb-path.md](awb-path.md)。）

## 3. 寄存器用途（从调用点逆向）

| 寄存器 | 用途 | 写它的函数 |
|---|---|---|
| 0x00 | 版本号（读高字节）/ 64 字节信息块 | `fpga_get_version`、`fpga_read_info_block` |
| 0x01 | 启动读出（脉冲） | `fpga_setup_readout`、`fpga_pulse_reg1` |
| 0x02 | 模式寄存器：bit 0x200 = 传感器时钟开关，bit 0x100，中断相关 | `fpga_setup_readout`、`fpga_set_sensor_clock`、`fpga_set_reg2_bit8` |
| 0x05 | 裁切/窗口模式位 + 中断相关 | `fpga_set_crop_window`、`fpga_attach_irq` |
| 0x06, 0x07 | 读出参数（开始时清零） | `fpga_clear_regs_6_7`、`fpga_setup_readout` |
| 0x08, 0x09 | 读出窗口参数 | `fpga_setup_readout` |
| 0x0a | 中断使能掩码（允许位 0x22d） | `fpga_irq_mask_bit`、`fpga_init` |
| 0x0b | 中断状态（读，在中断服务里） | `fpga_irq_dispatch` |
| 0x0c, 0x0d | 32 位计数器（读，0xd 高 / 0xc 低） | `fpga_read_counter32` |
| 0x0f | **2048 字的校正查找表**（双输出校正 LUT），用 burst 写 | `fpga_load_lut_2k` |
| 0x10, 0x11, 0x13 | **时序寄存器**（来自设置里的读出模式字节） | `fpga_set_timing_regs` |
| 0x12 | 通道选择位 | `fpga_read_info_block` |
| 0x13 | 另有 bit 0x100 | `fpga_set_reg13_bit8` |
| 0x1b | 使用计数门控的一个使能位（state 3） | `fpga_reg1b_ref` / `_unref` |
| 0x1c–0x1f | **裁切/窗口坐标** | `fpga_set_crop_window` |
| 0x34 | 窗口模式位 | `fpga_set_crop_window` |
| 偏移 0x1000(窗口) | 预览 / 统计窗口（读），960 字 | 0x3cc5a |

## 4. 中断

FPGA 通过一根中断线通知 BF547。`fpga_irq_dispatch`（0x68760）读状态寄存器 0x0b，按位分发到注册的处理函数（`fpga_set_irq_handler` / `fpga_attach_irq`），没有登记的源转交给相机参数对象。允许的中断源掩码是 0x22d。

## 5. 事件同步

BF547 侧用事件标志 0x296d24 与 FPGA 中断同步：`fpga_wait_event`（0x69e90）最多等一个超时，`fpga_signal_event`（0x69f10）由中断置位。

## 6. 和图像修改需求的关系（安全）

- **寄存器 0x10/0x11/0x13（时序）、0x01（启动读出）、0x02 bit0x200（传感器时钟）绝对不碰**——这些就是"传感器读出/时序"，动了可能损坏传感器或得到坏数据。
- 寄存器 0x0f 的 2048 字 LUT 是 FPGA 侧的**双输出校正表**，由出厂 DULOUTP 校准数据生成。这跟你要的"像素映射/坏点"不是一回事（坏点表在别处，见 firmware-audit.md），而且它属于出厂校准，按安全规则不改。
- 结论：**FPGA 不是我们改画质的地方**。你要的色调/LUT/白平衡都在 BF561 和 BF547 的 JPEG 流程里做，FPGA 只负责把原始传感器数据读出来，保持原样最安全。
