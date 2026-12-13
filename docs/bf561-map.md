# BF561 image DSPs (DP1 = bf0, DP2 = bf1): function map and data flow, firmware 1.216

Evidence tags: **[V]** = verified from the disassembly (`tools/bf561.py dis`, cross-checked with constants, calls and memory accesses); **[I]** = inferred (from names, call structure or data, not traced instruction by instruction). Companion documents: `docs/luts-formats.md` (LUTS archive formats, byte for byte) and `tools/luts.py`.

## 0. Overview

- **Two BF561 chips, four cores.** DP1 (`work/unpacked/BF561/bf0`) and DP2 (`bf1`). Each BF561 runs the same pipeline on both of its cores (A and B), each core on one vertical stripe of the sensor. [V]
- **Map file.** `bf0.map` contains two symbol tables. **Table 0 (the first one) matches the loaded code**: every function start in table 0 is a valid prologue or a known entry, and the call targets in the code land on table-0 symbols. **Table 1 is from a different build** (it contains names such as `ExecuteContrast_11LUT8_*` that do not exist in the loaded image, and its addresses do not match). All names below come from table 0. Names are truncated to 24 characters by the map. [V]
- **Memory layout (bf0; bf1 differs only in data-symbol addresses):** [V]

  | Region | Core A | Core B | Use |
  |---|---|---|---|
  | L1 code | 0xffa00000.. (bank 0), 0xffa10000.. | 0xff600000.., 0xff610000.. | Hot kernels, ISRs, scheduler |
  | L1 data A/B | 0xff800000 / 0xff900000 (`g_MemL1A`/`g_MemL1B`, 32 KB each) | 0xff400000 / 0xff500000 | Block buffers for the stages |
  | L1 scratch | 0xffb00000 (task stacks) | 0xff700000 (task stacks) | |
  | L2 data | 0xfeb00000..0xfeb03000 | 0xfeb03000..0xfeb04210 | Per-core globals (`g_L2Parameter`, `g_L2TransferL3L1`, ...) |
  | L2 code | 0xfeb10004..0xfeb17530 | 0xfeb18000..0xfeb1ddbc | Setup code, C-variant kernels, runtime |
  | L2 shared | 0xfeb1e000.. | same | `g_CoreStatus` 0xfeb1e010, `g_CurrentProcessingSetti` 0xfeb1e064, `g_ProcessingList` 0xfeb1e0a8, `g_FastPreview` 0xfeb1e464 |
  | SDRAM | raw buffer i at i x 0x1450000; output 0x0a280000; LUT spaces 0x0b800000 (PROCESS), 0x0bd00000 (CCD), 0x0be00000, 0x0bf00000 | | |

- **Stripes.** `Init` sets the sensor to 5268 x 3516 and each core's x-range from its stripe mode W[ctx+0x54] (set by `InitInterpolation`): [V]

  | DSP / core | Mode | Sensor x | Raw line in this DSP's buffer | Output columns |
  |---|---|---|---|---|
  | DP2 core A | 1 | 0..1513 | 3028 px (both DP2 stripes side by side) | 1482 |
  | DP2 core B | 2 | 3754..5267 | | 1482 |
  | DP1 core A | 3 | 1450..2633 | 2368 px (both DP1 stripes) | 1152 |
  | DP1 core B | 4 | 2634..3817 | | 1152 |

  Neighbouring stripes overlap by 64 px (1450..1513, 3754..3817) for the filter borders; 32 px are dropped per stripe, giving 2 x 1482 + 2 x 1152 = 5268 output columns. [V for ranges and line widths; the exact split of the 32 px is I]. The CCD's two readout halves meet at x = 2634, the boundary between DP1's two stripes, which is why only DP1 runs the dual-output (seam) correction. [V for the code condition; the physical meaning is I]

## 1. Processing order in one sentence

BF547 sends the LUT archives -> `RI_Start` -> per frame: `SetNextImage` arms PPI1, the FPGA pushes the RAW stripe into SDRAM -> `AppendSettings` queues a job -> core A pops it and notifies core B -> both cores `SetProcess` + `Run`: frame-level dual-output and blemish passes, then per 32-line block Get -> Shading -> Blinker -> (DNG noise | WB -> green interp. -> noise -> sharpen -> R/B interp. -> matrix + tone LUT -> YCbCr) -> Put -> `IP_FinishLines` -> PF3 pulses tell the BF547 to read finished lines over PPI0. [V]

## 2. Function map (bf0, both cores)

Every function in map table 0 appears once below. "Core A" is the address used by core A (L1 0xffa.. or L2 0xfeb10000..0xfeb17fff); "Core B" is core B's copy (L1 0xff6.. or L2 0xfeb18000..). The code of the two copies is the same apart from addresses; "-" means the function exists on that core only. Size is from the map (0 = alias label).

### 2.1 Boot, RTOS kernel, inter-core status

| Core A | Core B | Size | Name (map, 24-char truncated) | What it does | Ev. |
|---|---|---|---|---|---|
| ffa00000 | ff600000 | 4 | `start` | Reset entry in L1: `JUMP.L L2_START`. | V |
| feb17364 | feb1dbec | 140 | `L2_START` | C runtime start: stack, CPLB/cache off, then jumps to `Kernel_Startup`. | I |
| feb1721c | feb1daa4 | 318 | `Kernel_Startup` | Creates the tasks in `g_KernelTasks`, starts the core timer and enters the scheduler. Core A tasks: NetSlave, TaskInterpolation, Idle. Core B tasks: TaskInterpolation, Idle. | I |
| ffa12962 | ff611b20 | 78 | `PlatformStartup` | Core A init: `SetupTrafficController`, `Sensor_Init`, `CoreStatusInit`, `PPI_PlatformInit`, `DMAInit`, `IM_Init`, `RI_Init`, `Kernel_InitCoreTimer`. The core B version (ff611b20) is shorter. | V |
| ffa1165e | - | 90 | `SetupTrafficController` | Sets DMA1 and DMA2 traffic-control registers (`DMAx_TC_PER`) and the system priority. | V |
| feb134f0 | feb1a288 | 306 | `DMAInit` | Sets up the memory-DMA streams used by `DMACopy` and the L1 window copies; creates `g_hSyncDMA`. | I |
| feb17078 | feb1d928 | 78 | `Kernel_InitCoreTimer` | Programs the core timer (TCOUNT/TPERIOD) that drives `Kernel_TickCount`. | I |
| feb170c6 | feb1d976 | 12 | `Kernel_StartCoreTimer` | Enables the core timer. | I |
| feb173f0 | feb1dc78 | 228 | `Kernel_TimerISR` | Core-timer ISR: increments `Kernel_TickCount` (the unit of `g_ProcessingTimings`) and calls the scheduler. | I |
| feb17406 | feb1dc8e | 0 | `Kernel_ContextSwitch` | Saves and restores task context (label inside `Kernel_TimerISR`). | I |
| ffa110e0 | ff610ff8 | 236 | `Kernel_DoScheduling` | Picks the next ready task. | I |
| ffa111cc | ff6110e4 | 128 | `Kernel_PendEvent` | Blocks the task until an event bit is posted. | I |
| feb12a90 | feb198c8 | 36 | `Kernel_PostEvent` | Posts an event from task level. | I |
| ffa1124c | ff611164 | 22 | `Kernel_ISR_PostEvent` | Posts an event from an ISR. | I |
| feb12a70 | feb198a8 | 30 | `Kernel_ClearEvent` | Clears an event. | I |
| ffa13fe8 | ff613fd4 | 16 | `Kernel_PendSemaphore` | Semaphore wait, built on PendEvent. | I |
| feb12ab4 | - | 36 | `Kernel_PostSemaphore` | Semaphore post. | I |
| ffa11262 | ff61117a | 24 | `Kernel_ISR_PostSemaphore` | Semaphore post from an ISR. | I |
| feb12ad8 | ff613fe4 | 16 | `Kernel_ClearSemaphore` | Resets a semaphore. | I |
| feb12a18 | feb19850 | 88 | `Kernel_Sleep` | Delays for n ticks. | I |
| ffa03fcc | ff603ff4 | 10 | `Kernel_Yield` | Yields the CPU. | I |
| ffa03fa8 | ff603fd0 | 36 | `Kernel_Lock` | Disables interrupts and scheduling (nesting counter `Kernel_LockCount`). | I |
| ffa03fd8 | ff610fd4 | 30 | `Kernel_Unlock` | Re-enables interrupts and scheduling. | I |
| feb170e8 | feb1d998 | 16 | `Kernel_SetVector` | Writes an EVT vector. | I |
| feb1711e | - | 40 | `Kernel_MaskVector` | Masks an IVG level. | I |
| feb170f8 | feb1d9a8 | 38 | `Kernel_UnmaskVector` | Unmasks an IVG level. | I |
| feb17146 | feb1d9ce | 142 | `Kernel_MapPeripheral` | Assigns a peripheral interrupt to an IVG (SICx_IARx). | I |
| feb171d8 | feb1da60 | 40 | `Kernel_GetCurrentTaskId` | Returns the running task id. | I |
| feb17200 | feb1da88 | 28 | `Kernel_TaskBottom` | Return trap for a finished task. | I |
| feb12ae8 | feb198f0 | 18 | `Kernel_IsCoreA` | Returns 1 on core A (DSPID). | I |
| feb170d8 | feb1d988 | 12 | `Task_Idle` | Idle task (IDLE loop). | I |
| feb17360 | feb1dbe8 | 4 | `_unknown_exception_occur` | Default exception stub. | I |
| ffa11280 | ff611198 | 130 | `CoreException` | Exception handler: records SEQSTAT and fault address in `pLastException`, `pFaultAddr` and `pCplbStatus`. | I |
| feb133f4 | feb1a196 | 80 | `InitWatchpointUnit` | Clears the watchpoint unit (debug). | I |
| feb13444 | feb1a1e6 | 60 | `CoreStatusInit` | Initialises the inter-core status block `g_CoreStatus` (shared L2 0xfeb1e010) and installs the supplemental-interrupt vector. | I |
| feb13480 | - | 44 | `CoreStatusNotifySlave` | Core A -> core B: sets a bit in `g_CoreStatus` and raises the supplemental interrupt. Bit 0 = new job, bit 2 = LUTs ready. | V |
| - | feb1a22c | 22 | `CoreStatusNotifyAcknowle` | Core B: acknowledges the supplemental interrupt. | I |
| - | ff611a30 | 240 | `COREB_Supplemental` | Core B supplemental-interrupt ISR. `g_CoreStatus` bit 0 calls `IM_StartSlave` (start job); bit 2 calls `RI_Start` (LUTs ready). Then acknowledges. | V |
| ffa11302 | ff61121a | 92 | `GetCoreStatus` | Locks and returns a pointer to `g_CoreStatus`. | V |
| ffa1135e | ff611276 | 16 | `CoreStatusRelease` | Unlocks `g_CoreStatus`. | V |
| feb133e8 | - | 12 | `ISR_GetCoreStatus` | Returns `g_CoreStatus` from an ISR. | I |
| ffa1136e | - | 24 | `ISR_SetStatusFlag` | Sets a status flag from an ISR. | I |
| feb134ac | feb1a242 | 32 | `SetErrorStatus` | Sets a busy or error bit in `g_CoreStatus`. That word is what `SPI_GetStatus` reports to the BF547. | I |
| feb134cc | feb1a262 | 34 | `ClearErrorStatus` | Clears that bit. | I |
| ffa11386 | - | 28 | `SetLastError` | Stores the last error code in `g_CoreStatus`. | I |
| feb13624 | feb1a3bc | 4 | `TempAligmentWord` | 4-byte alignment filler; not code. | V |

### 2.2 Command link from the BF547 (SPORT0 "SportNet") and command handlers

| Core A | Core B | Size | Name (map, 24-char truncated) | What it does | Ev. |
|---|---|---|---|---|---|
| feb13a48 | - | 266 | `Task_NetSlave` | Core A task "SportNet slave": receives a 64-byte frame on SPORT0, looks the command up in `g_pSportNetFunctions` {cmd, handler, payload length}, checks the XOR checksum (`SportCalcChecksum`), calls the handler and sends the 64-byte answer frame. | V |
| ffa129c6 | - | 152 | `SportInit` | SPORT0 init: TCR1 0x603, TCR2 0x10f, RCR1 0x401, RCR2 0x10f (16-bit words, secondary channel enabled), clock dividers 0, sticky status cleared. Mirrors the BF547 side. | V |
| ffa12bfc | - | 46 | `SportWrapperInit` | Hooks the SPORT0 RX DMA interrupt and creates `g_hPendSportInterrupts`. | V |
| ffa10240 | - | 218 | `SportRxDmaInterrupt` | SPORT0 RX-DMA-done ISR: posts the receive event. | V |
| ffa12b0c | - | 162 | `SportRecvBuffer` | Arms SPORT0 RX DMA into `g_RcvBuffer` (64 bytes). | V |
| ffa12a60 | - | 144 | `SportSendBuffer` | Sends a buffer over SPORT0 TX (DMA). | V |
| ffa12af0 | - | 26 | `SportClrFifo` | Drains the SPORT0 RX FIFO. | V |
| ffa12be8 | - | 18 | `SportWaitForRcv` | Waits forever for an RX frame. | V |
| ffa12bb0 | - | 54 | `SportWaitForRcvTimeout` | Waits for an RX frame with a timeout (used by `SPI_ReadMem` for the 0x55 handshake). | V |
| ffa129b0 | - | 22 | `SportCalcChecksum` | XOR of the payload bytes (frame byte 6). | V |
| feb13728 | - | 64 | `SPI_GetID` | cmd 0 GetID: short answer built from the byte at 0xfeb00000 (firmware/ID byte). | I |
| ffa122c8 | - | 254 | `SPI_GetStatus` | cmd 1 GetStatus: answers 42 bytes: `g_CoreStatus` words (+4, +0x40..+0x4c: state, finished lines per core), archive cache state, and the PPI1 RX DMA current count (0xffc01c64 = RAW-receive progress). | V |
| ffa11f10 | - | 152 | `SPI_AccessMem` | cmd 2 AccessMem {u32 addr, u32 value, s32 n}: debug peek and poke of any BF561 address. Debug shell only. | I |
| ffa12434 | - | 80 | `SPI_SetNextImage` | cmd 3 SetNextImage {u8 raw index}: arms PPI1 to receive the next RAW frame into raw buffer idx (`Sensor_InitTransfer` with 2368 px on DP1, 3028 px on DP2, x 3516 lines; then `Sensor_Enable`). | V |
| ffa124f4 | - | 98 | `SPI_AppendSettings` | cmd 4 AppendSettings (37-byte settings block): queues the block in `g_ProcessingList` (DP1 only if bCheck == 0; DP2 always) and answers 39 bytes from `GetImageDimensions` (size and stripe widths). | V |
| ffa12484 | - | 112 | `SPI_TransferStart` | cmd 5 TransferStart (23 bytes = merged dimensions): sets up the PPI0 output DMA (`PPI_SetupTransfer`) and the line/byte counters at `g_CurrentProcessingSetti` +0x10..+0x1c, then `IP_AllowInit`. | V |
| ffa125b0 | - | 16 | `SPI_TransferStop` | cmd 6 TransferStop: `IP_CloseTransfer`. | V |
| ffa12556 | - | 74 | `SPI_TransferArchive` | cmd 7 TransferArchive (9 bytes; byte 4 = archive index): arms SPI-slave DMA to receive a LUTS sub-archive into `IM_GetLutSpace(index)`. | V |
| ffa125a0 | - | 16 | `SPI_TransferArchiveDone` | cmd 8 TransferArchiveDone: `RI_Start`, which tells both cores the LUTs are present. | V |
| ffa123c6 | - | 110 | `SPI_ReadMem` | cmd 0x0a ReadMem {u32 addr, 0, u32 len}: bulk read of BF561 memory back to the BF547 over SPORT. Debug shell `bfread`. | I |
| ffa122ac | - | 28 | `SPI_GetTmings` | cmd 0x0b GetTimings (DP1 only): answers `g_ProcessingTimings` (14 tick counters, 56 bytes). | V |
| ffa11fec | - | 704 | `SPI_FastPreview` | cmd 0x0c FastPreview (26 bytes): renders a 320x240 RGB view of a stored raw buffer, using a LUT from `IM_GetLutSpace`, into `g_FastPreview`; sends it to the BF547 over SPI (`SPI_SetupDMABigDataForFa`). | I |
| feb13818 | - | 296 | `SPI_SetupDMABigData` | Programs SPI_CTL (0x423 then 0x422: slave, 8-bit, DMA receive) and DMA2 ch4 (0xffc00d00, CONFIG 0xb0 then 0xb2: 2D, write to memory, byte-wide) for the archive download. | V |
| feb13768 | - | 176 | `SPI_SetupDMABigDataForFa` | Programs SPI + DMA2 ch4 to transmit the fast-preview buffer. | I |

### 2.3 LUTS archive reception, LUT lookup, job queue

| Core A | Core B | Size | Name (map, 24-char truncated) | What it does | Ev. |
|---|---|---|---|---|---|
| ffa11bbe | ff6115e2 | 38 | `RI_Init` | Clears the "LUTs ready" event. | V |
| ffa11be4 | ff611608 | 38 | `RI_Start` | Posts "LUTs ready" (core A) and notifies core B (`CoreStatusNotifySlave` bit 2). | V |
| ffa11c0a | ff61161e | 50 | `RI_WaitForStart` | Task waits for "LUTs ready" before calling `InitInterpolation(...,0)`. | V |
| ffa12656 | - | 50 | `IM_Init` | Initialises `g_ProcessingList` (14-entry ring of 68-byte jobs) and its semaphore. | V |
| - | ff611970 | 40 | `IM_InitSlave` | Core B: initialises its job-wait event. | I |
| - | ff611998 | 22 | `IM_StartSlave` | Core B: posts "job available" (called from `COREB_Supplemental`). | I |
| feb13940 | - | 162 | `IM_AppendItem` | Copies the 37-byte settings into the next list slot (+4 + 68*i) and adds three addresses: +0x28 = output buffer 0x0a280000, +0x2c = raw idx * 0x1450000, +0x30 = black-frame idx * 0x1450000. Posts the semaphore. Error -2001 if 14 jobs are queued. | V |
| ffa126f4 | ff6119ae | 62 | `IM_WaitForJob` | Waits on the job semaphore (core B: on the slave event). | V |
| ffa12688 | - | 108 | `IM_GetHead` | Pops the oldest job (68 bytes) from `g_ProcessingList`. | V |
| ffa1262a | - | 22 | `IM_SetCurrentJob` | Copies the job to `g_CurrentProcessingSetti` (shared L2 0xfeb1e064; core B reads it). | V |
| ffa12640 | ff61195a | 12 | `IM_GetCurrentJob` | Returns `g_CurrentProcessingSetti`. | V |
| ffa1264c | ff611966 | 10 | `IM_GetRawBuffer` | Returns the SDRAM address of raw buffer i (i * 0x1450000). | I |
| ffa125f8 | ff611928 | 50 | `IM_GetLutSpace` | Archive base in SDRAM: 0 -> 0x0bd00000 (CCD), 1 -> 0x0b800000 (PROCESS), 2 -> 0x0be00000, 3 -> 0x0bf00000. | V |
| ffa125c0 | ff6118e8 | 56 | `IM_Lt2Index` | LUT id -> cache slot in `g_ArchiveEntries`: 0x12->0, 0x11->1, 0x01->2, 0x02->3, 0x03->4, 0x20->5, 0x13->6. | V |
| ffa03ff8 | ff611920 | 8 | `IM_Lt2ArchiveIndex` | LUT id & 0xf = PWAD directory index. | V |
| ffa12732 | ff6119c6 | 100 | `IM_GetLut` | LUT id -> SDRAM pointer. Fetches the 16-byte PWAD directory entry {off, size, name[8]} at space + 12 + 16*idx into the cache, then returns space + off. Id 0x20 returns the raw space-2 base. | V |
| feb15f1c | feb1c7cc | 76 | `LutsFile` | Data: copy of the 0x4c-byte `PROCESS/LUTS` header (not code). | V |
| feb15f68 | feb1c818 | 364 | `gsm` | Data: 364-byte block copied from LUTS+0x770; never read. | V |
| feb160d4 | feb1c984 | 188 | `gcl` | Data: 188-byte block copied from LUTS+0x8dc; never read. | V |

### 2.4 RAW input from the FPGA (PPI1)

| Core A | Core B | Size | Name (map, 24-char truncated) | What it does | Ev. |
|---|---|---|---|---|---|
| feb13628 | - | 6 | `Sensor_Init` | Empty stub (6 bytes). | V |
| feb1362e | - | 44 | `Sensor_Enable` | Sets the PPI1 enable bit and DMA1 ch1 enable: starts RAW capture from the FPGA. | V |
| feb1365a | - | 44 | `Sensor_Disable` | Clears PPI1 and DMA1 ch1 enable. | V |
| feb13686 | - | 162 | `Sensor_InitTransfer` | Programs PPI1 (CONTROL 0xb90c: 16-bit samples, external frame sync; COUNT = width-1; FRAME = 3516; DELAY = 3) and DMA1 ch1 (descriptor `g_PPI1Descriptor`, config 0x473a, 2D, 32-bit words) to write one RAW frame into the raw buffer. | V |

### 2.5 Job start, table loading and per-job parameter setup

| Core A | Core B | Size | Name (map, 24-char truncated) | What it does | Ev. |
|---|---|---|---|---|---|
| feb139e8 | feb1a3c0 | 92 | `Task_TaskInterpolation` | Main processing task, one per core. `InitInterpolation(clear)`, waits for LUTs, `InitInterpolation(load)`, then forever: wait for job, pop, `StartInterpolation`. | V |
| ffa11c3c | ff611650 | 194 | `InitInterpolation` | With R2=1: clears `g_L2TransferL3L1` and `g_L2Parameter`. With R2=0: sets stripe mode W[+0x54] (bf0 3/4, bf1 1/2), fetches the LUT pointers (LUTS, BLEMISH, WREF, space 2, LENS), L1 bases and raw buffer, then calls `Init`. On failure it latches the error code in `g_CoreStatus` and spins. | V |
| feb16190 | feb1ca40 | 802 | `Init` | Per-core setup. Fills the geometry: sensor 5268x3516, block 32, the stripe x-range per mode (1: 0..1513, 2: 3754..5267, 3: 1450..2633, 4: 2634..3817), raw line width (DP1 2368, DP2 3028). Calls `LoadVignettingDataL3`, `LoadLutDataL3`, `LoadBlemishDataL3`, `LoadShadingDataL3`, `MaxBorder`. Error codes 9/2/4/5/6/8. | V |
| feb12140 | feb18f78 | 138 | `LoadVignettingDataL3` | Validates `PROCESS/LENS` (version 10) and copies its header to `g_lf` and the 624-byte block to L2+0x8a0. | V |
| feb15d80 | feb1c630 | 412 | `LoadLutDataL3` | Validates `PROCESS/LUTS` (version 13) and copies its parameter blocks into `g_L2Parameter` (see luts-formats.md 6). | V |
| feb13cd4 | feb1a584 | 280 | `LoadBlemishDataL3` | Parses the `CCD/BLEMISH` header into the defect descriptor at L2+0x10 (pointer at +0x14). | V |
| feb16f3c | feb1d7ec | 316 | `LoadShadingDataL3` | Loads the `CCD/WREF` white-reference grid (166x111 cells of 16x16 Bayer quads) and converts it in place to Q13 gains 2^28/v (modes 1 and 3 only, so the conversion happens once per DP). | V |
| feb16618 | feb1cec8 | 54 | `MaxBorder` | Computes the maximum filter border (overlap rows and columns) over all stages. | I |
| ffa11e72 | ff61188c | 154 | `StartInterpolation` | Job dispatcher. Format byte 0/1 (Raw) goes to `StartInterpolation_Aoi`; 2 (DNG) and 3 (JPEG) go to `StartInterpolation_Jolos`. Stores elapsed ticks in `g_CoreStatus`. | V |
| ffa11d6a | ff61177e | 146 | `StartInterpolation_Aoi` | RAW pass-through: copies the central part of every raw line (DP1 2304 px, DP2 2964 px; the 32-px overlap is dropped) to the output buffer, 8 lines at a time, and feeds `IP_FinishLines`. No correction at all. | V |
| ffa11cfe | ff611712 | 108 | `DelayRawCopy` | Sleeps until enough raw lines have arrived before the pass-through copy. | I |
| ffa11dfc | ff611816 | 118 | `StartInterpolation_Jolos` | Processed path: `SetProcess` then `Run`. The return code goes into `g_CoreStatus`. | V |
| feb11430 | feb18268 | 142 | `SetProcess` | Per job: copies the raw, black and output addresses from the job into `g_L2TransferL3L1`, then `SetStructParameter`, `Set`, `InitL1MemoryProcessing`. | V |
| feb167e0 | feb1d090 | 292 | `SetStructParameter` | Decodes the 37-byte settings into `g_L2Parameter` (field map in section 5). | V |
| feb16904 | feb1d1b4 | 1548 | `Set` | Builds the process-flag word L2+0 (JPEG 0x17ff, DNG 0x3407, raw 0x1401). Selects the tone LUT and matrix (`SetLutL3`, `SetMatrixL3`), per-ISO and per-sharpness parameters, noise parameters, `LoadISODataL1` and the output geometry. If flag bit 12 is set: the lens shading (`IsVignettingNew_T`, `GetVignettingData_T`, `CalculateWhiteRefImage2`). | V |
| feb15d54 | feb1c604 | 44 | `SetLutL3` | L2+0x7a4 = LUTS + hdr[1] + 2048*(10*[0x7a0] + 5*[0x78c] + [0x790]): tone LUT for (ISO family, colour space, contrast). | V |
| feb15d1e | feb1c5ce | 54 | `SetMatrixL3` | L2+0x7ac = LUTS + hdr[2] + 36*idx; idx = 10 if [0x794] == 5, else 5*[0x78c] + [0x794] (colour space, saturation). | V |
| feb16f10 | feb1d7c0 | 42 | `LoadISODataL1` | Per-ISO black level and two per-ISO values from the ISO section into L2+0x7c..0x84. | V |
| feb1664e | feb1cefe | 396 | `GetActBorder` | Computes the border actually needed for the enabled stages. | I |
| feb126e8 | feb19520 | 364 | `IsVignettingNew_T` | Checks whether lens, aperture or ISO changed since the last lens-shading table was built. | I |
| feb12854 | feb1968c | 446 | `GetVignettingData_T` | Fetches the lens record (lens code from settings byte 0x16, aperture byte 0x20) from LENS into `g_lr`. | I |
| feb114c0 | feb182f8 | 2638 | `CalculateWhiteRefImage2` | Builds the per-stripe gain image: WREF white reference x lens vignetting and colour shading (soft-float). Calls `CalculateWhiteRefBlock1` per block and writes it back to SDRAM. | V |
| ffa03658 | ff603898 | 1526 | `CalculateWhiteRefBlock1` | Bilinear interpolation of the coarse gain grid to per-pixel gains for one block. | I |
| feb121cc | feb19004 | 292 | `Rule01_Fac` | Lens-shading factor rule 1 (float). **Not dead**: `CalculateWhiteRefImage2` loads its address (feb1158a; core B feb183c2) and calls it via `CALL (P0)` at feb116f2. | V |
| feb122f0 | feb19128 | 1016 | `Rule03_Fac` | Lens-shading factor rule 3 (float). **Not dead**: address loaded at feb115d8 (core B feb18410), called via `CALL (P0)` at feb116f2. | V |
| ffa12796 | - | 460 | `GetImageDimensions` | Answer of AppendSettings: output width and height for format and resolution (5 JPEG sizes) plus the four stripe widths. Calls `GetImageDimension` and `isMono`. | V |
| feb10990 | - | 226 | `GetImageDimension` | Width and height scaling for one resolution code (1, 3/4, 1/2, 1/3, 1/4). | I |
| ffa13fda | - | 10 | `isMono` | Returns 0 (stub; monochrome is handled through the matrix and the Y-only path). | V |
| feb164b8 | feb1cd68 | 350 | `CalculateNoiseParameter` | From the per-ISO noise strength W[L2+0x264] and W[L2+0x266] (float math), fills the thresholds used by `Process_Noise` and `Process_DNGNoise` at L2+0x238. | V |
| feb11f10 | feb18d48 | 558 | `LoadAndModifySharpnessDa` | Copies the 2050-entry s16 sharpening curve for the ISO into L1 and scales it by sharpening mode L2+0x658 (1..7: >>2, >>1, x1, x2, x4, x1.5, x3), clamping to +-2048. | V |

### 2.6 Pipeline driver, L1 memory and DMA helpers

| Core A | Core B | Size | Name (map, 24-char truncated) | What it does | Ev. |
|---|---|---|---|---|---|
| ffa10320 | ff610000 | 3518 | `Run` | The pipeline. Frame-level passes first: CorrectionDualOutput, blemish. Then a loop over 32-row x stripe blocks running the stages selected by the flag word L2+0, then the Put function for the final data format, then `IP_FinishLines` with the scaled line count. Each stage adds its tick delta into `g_ProcessingTimings`. | V |
| feb104be | ff6133b6 | 416 | `InitL1MemoryProcessing` | Partitions `g_MemL1A`/`g_MemL1B` (32 KB each) into the ping-pong block buffers for the enabled stages. | I |
| feb10378 | ff613270 | 326 | `CheckL1MemoryProcessing` | Checks that a stage output fits its L1 buffer. On failure `Run` returns a stage error code (2..10). | V |
| ffa10000 | ff600008 | 576 | `DMACopy` | Low-level memory DMA (MDMA) 1D/2D copy with a completion wait. | I |
| ffa113be | ff61129e | 24 | `WaitForDMA` | Waits for the MDMA semaphore. | I |
| ffa113d6 | ff6112b6 | 28 | `ReleaseDMA` | Releases the MDMA channel. | I |
| ffa113f2 | ff6112d2 | 76 | `DMACopyWindow` | 2D MDMA: copies a rectangular window (x, y, w, h, stride) of a 16-bit SDRAM image into a dense L1 buffer. This is the "LoadL3L1" primitive. | V |
| ffa1143e | ff61131e | 116 | `DMACopyBackWindow` | 2D MDMA: copies a dense L1 buffer back into a window of an SDRAM image ("SaveL1L3"). | V |
| ffa114b4 | ff611394 | 346 | `memcpy32` | Large copy by MDMA in 32-bit units. Used by the raw pass-through (`StartInterpolation_Aoi`). | V |
| ffa1160e | ff6114ee | 80 | `DMAmemcpy` | Generic copy: MDMA for large blocks, `direct_memcpy` for small ones. Used by all `Load*L3` functions to pull LUTS data from SDRAM. | V |
| ffa113a8 | ff611288 | 22 | `direct_memcpy` | CPU copy for short blocks, the fallback of `DMAmemcpy`. | I |
| ffa11fa8 | - | 22 | `memcpy` | memcpy (small, L1). | V |
| feb174d4 | feb1dd5c | 94 | `memset` | memset. | V |
| feb13330 | - | 84 | `__memcpy2` | Runtime memcpy (byte-wise; used for command payloads). | V |

### 2.7 Frame-level corrections (before the block loop): timing slots 1 "DualOutput", 0 "Blemish"

| Core A | Core B | Size | Name (map, 24-char truncated) | What it does | Ev. |
|---|---|---|---|---|---|
| feb10004 | ff612efc | 882 | `CorrectionDualOutput` | Frame-level fix of the two-output CCD seam at x = 2634. Only DP1 (stripe modes 3/4), only if flag bit 10 and L2+0x840 >= 0. Works on a vertical band around the seam, 2D-DMA windows in and out, per-ISO factor L2+0x83c. | V |
| ffa13c60 | ff612b80 | 890 | `Process_DualOutputCorrec` | Seam-correction kernel used when L2+0x840 == 2 (settings byte 0x15 bit 0). | V |
| ffa01118 | ff601358 | 1198 | `Process_DualOutputCorrec` | Seam-correction kernel used when L2+0x840 == 0 (no settings path sets 0 in 1.216). | V |
| feb13cb6 | feb1a566 | 28 | `LoadBlemishL1` | Points the defect-list walker at the current stripe (tiny wrapper). | I |
| feb13b58 | feb1a408 | 350 | `ClusterDefektInit000` | Initialises the cluster-defect (multi-pixel blemish) iterator for a stripe. | I |
| ffa13348 | ff612268 | 2326 | `CorrectionBlemishes` | Frame-level blemish (defect) correction on the raw buffer, and on the black frame if present. Walks the BLEMISH list: points -> `PunktDefektKorrektur000`-style fix, columns -> `DoubleColumnCorrection`, clusters -> `ClusterDefektKorrektur00`. | V |
| ffa12d84 | ff611ca4 | 1472 | `DoubleColumnCorrection` | Replaces defective (single or double) columns by interpolating from same-colour neighbour columns. | I |
| ffa0071c | ff60095c | 220 | `ClusterDefektKorrektur00` | Entry called by `CorrectionBlemishes` for each cluster record (w x h mask); uses `ClusterDefektInit000`. | V |
| ffa00574 | ff6007b4 | 422 | `ClusterDefektKorrektur00` | Worker: corrects the pixels of one cluster, choosing the interpolation direction with `ClusterDefektRichtungsKo`. | I |
| ffa00356 | ff600596 | 540 | `ClusterDefektRichtungsKo` | Direction-aware ("Richtung") interpolation for cluster pixels. | I |

### 2.8 Per-block stages in execution order (flag bits and timing slots in section 3.1)

| Core A | Core B | Size | Name (map, 24-char truncated) | What it does | Ev. |
|---|---|---|---|---|---|
| feb10a72 | ff613882 | 196 | `L3L1_Get` | Stage "LoadL3L1": DMA of the next block window (raw, black frame or output) from SDRAM into L1. | V |
| ffa03c52 | ff603e92 | 316 | `Process_Shading` | Stage "Shading": out = blk + ((in - blk [- blackframe]) * gain_Q13 >> 13), clamped 0..0x3fff (14-bit). | V |
| ffa007f8 | ff600a38 | 784 | `LMBlinkerSuche000` | "Blinker" search: finds hot or flashing pixels in the block (outliers against same-colour neighbours) and hands each to `PunktDefektKorrektur000`. | V |
| ffa12c2c | ff611b4c | 342 | `PunktDefektKorrektur000` | Replaces one defective pixel by the mean of its same-colour neighbours. Called by the Blinker search. | I |
| ffa026b0 | ff6028f0 | 732 | `Process_DNGNoise` | DNG-only noise filter on CFA data: [1 2 1]/4 or [1 2 2 2 1]/8 same-colour smoothing, then an edge-adaptive blend with the original using a level LUT and threshold. | V |
| ffa02e90 | ff6030d0 | 510 | `Process_WB` | Stage "WhiteBalance" on the Bayer block: out = blk + ((in - blk) * g >> 14), clamped 0..0x3fff. Gains are Q14 u16 (0x4000 = 1.0); the channel with gain 1.0 is skipped. | V |
| feb10660 | ff613558 | 810 | `GreenInterpolationWithCo` | Stage "InterpolationGreen": directional green interpolation with colour-difference correction. Uses the ASMFilter kernels and `ASMRedBlueAndGreenDiffer`. | V |
| ffa03e00 | ff610e30 | 0 | `ASMFilter_010_101_010_2` | Assembly kernel: 4-neighbour (cross) average / 2-tap filter on the Bayer plane. | I |
| ffa000be | ff6002fe | 0 | `ASMFilter_101_040_101_An` | Assembly kernel: diagonal + centre (1 0 1 / 0 4 0 / 1 0 1) filter. | I |
| ffa0024e | ff60048e | 0 | `ASMFilter_101_000_101_2` | Assembly kernel: diagonal-only average. | I |
| ffa00008 | ff600248 | 0 | `ASMRedBlueAndGreenDiffer` | Assembly kernel: R-G and B-G colour differences (saturating, 16-bit). | V |
| ffa02990 | ff602bd0 | 1278 | `Process_Noise` | Stage "Noise" (JPEG path) on 16-bit RGB planes: Gaussian smoothing (`ASMGauss3`, `Gauss5/13/17/21CDI`, `ASMBox9CDI`) and an image difference (`ASMAbsImgDiff`) for edge-adaptive chroma/luma noise reduction. Kernel size from the ISO parameters. | V |
| ffa015c8 | ff601808 | 0 | `ASMGauss3` | Assembly 3x3 Gaussian. | I |
| ffa01720 | ff601960 | 0 | `ASMGauss5` | Assembly 5x5 Gaussian (no caller in 1.216). | V |
| ffa024ec | ff60272c | 452 | `Gauss5CDI` | 5-tap Gaussian on CDI. | I |
| ffa0222c | ff60246c | 704 | `Gauss13CDI` | 13-tap Gaussian on CDI. | I |
| ffa01ef4 | ff602134 | 822 | `Gauss17CDI` | 17-tap Gaussian on CDI. | I |
| ffa01af0 | ff601d30 | 1028 | `Gauss21CDI` | 21-tap Gaussian on the colour-difference image (CDI). | I |
| ffa00b08 | ff600d48 | 0 | `ASMBox9CDI` | Assembly 9x9 box filter on the colour-difference image. | I |
| ffa01a88 | ff601cc8 | 0 | `ASMAbsImgDiff` | Assembly |A - B| of two planes. | I |
| ffa03d90 | ff610dc0 | 112 | `Process_Sharpness` | Stage "Sharp": skipped unless sharpening mode L2+0x658 is 1..7. Calls `ASMUMGauss3LUT`. | V |
| ffa018b0 | ff601af0 | 0 | `ASMUMGauss3LUT` | Assembly unsharp mask: detail = in - Gauss3(in), boost = LUT[detail] (the curve from `LoadAndModifySharpnessDa`), out = clamp(in + boost, 0..0x3fff). | V |
| ffa03410 | ff603650 | 0 | `ASMRedBlueInterpolation1` | Stage "InterpolationRedBlue": fills R and B at every site from the colour differences. | V |
| ffa00cc4 | ff600f04 | 566 | `ExecuteColorMatrix_14FM1` | Stage "ColorMatrix" dispatcher on resolution code 0..4: code 0 runs `ASMExecuteColorMatrix_10`; codes 1..4 run the L2 variants, which also downscale. | V |
| ffa00f00 | ff601140 | 0 | `ASMExecuteColorMatrix_10` | Assembly kernel, full size. Per pixel: subtract offset (sat. >=0); pick matrix 0 if G <= R else matrix 1 (+18 bytes); 3x3 s16 multiply, >>16, clamp 0..2047; 8-bit = LUT[v]; packs R,G,B bytes (RGB888) into L1. | V |
| feb147ac | feb1b05c | 5490 | `ExecuteColorMatrix_14FM1` | Matrix + tone LUT with 3/4 resampling (resolution code 1). | I |
| feb14540 | feb1adf0 | 620 | `ExecuteColorMatrix_14FM1` | Matrix + tone LUT with 1/2 downscaling (resolution code 2). | I |
| feb13df0 | feb1a6a0 | 856 | `ExecuteColorMatrix_14FM1` | Matrix + tone LUT with 1/3 downscaling (resolution code 3). | I |
| feb14148 | feb1a9f8 | 1016 | `ExecuteColorMatrix_14FM1` | Matrix + tone LUT with 1/4 downscaling (resolution code 4). | I |
| ffa03090 | ff6032d0 | 896 | `Process_FPGA_YCrCb` | Stage "ConvertYCrCb": RGB888 -> JFIF YCbCr (Q14 BT.601: 0.299/0.587/0.114, -0.1687/-0.3313/0.5, 0.5/-0.4187/-0.0813, +128), 4:2:2 horizontal, written in JPEG MCU order: 256-byte MCU = Y0[64] Y1[64] Cb[64] Cr[64]. If the mono flag L2+0x79c is set it calls `Process_FPGA_Y`. | V |
| feb111c8 | feb18000 | 612 | `Process_FPGA_Y` | Monochrome variant: luminance only, in the same 8x8-block order. | I |
| feb10b36 | ff613946 | 224 | `L3L1_Put16Bit` | Stage "SaveL1L3", format 1: writes the 16-bit Bayer block back to the SDRAM output (DNG data, and the raw-total/raw-with-corrections path). | V |
| feb10c18 | ff613a28 | 88 | `L3L1_Put16BitRGB` | Format 2: writes three 16-bit planes (calls `L3L1_Put16Bit` per plane). Used only if the chain stops after interpolation, noise or sharpening. | V |
| feb10c70 | ff613a80 | 614 | `L3L1_Put3rgb` | Format 3: writes the RGB888 block to SDRAM. | V |
| feb10ed6 | ff613ce6 | 750 | `L3L1_Put3yycrcb` | Format 4: writes the YYCbCr MCU stream to SDRAM (the normal JPEG path). | V |

### 2.9 Output to the BF547 (PPI0 + PF3 handshake)

| Core A | Core B | Size | Name (map, 24-char truncated) | What it does | Ev. |
|---|---|---|---|---|---|
| ffa11986 | - | 84 | `IP_AllowInit` | Arms the output side for a new job (from `SPI_TransferStart`). | V |
| ffa11ad4 | ff6115a2 | 18 | `IP_Start` | Resets the output-line counter for a job. | V |
| ffa11a86 | ff611540 | 78 | `IP_FinishLines` | Records n finished output lines in `g_CoreStatus` (+0x3c core A, +0x40 core B) and calls `IP_GenerateReadRequests` with the smaller of the two. | V |
| ffa119f4 | - | 146 | `IP_GenerateReadRequests` | Flow control: once 160 lines are ahead of the BF547 read position `iLineReq`, starts PPI0 (`PPI_Enable`) and toggles the PF3 request line once per 16 lines (`TogglePPITransfer`). If this DP is not PPI owner, waits on the DMA count. | V |
| ffa11ae6 | ff6115b4 | 216 | `IP_Finished` | End of job: flushes the remaining lines, clears the request line. | V |
| ffa119da | - | 26 | `IP_CloseTransfer` | Stops the PPI0 output (`PPI_Disable`). | V |
| ffa116e4 | - | 60 | `PPI_PlatformInit` | PF3 = output, cleared (request/handshake line to the BF547); DMA1 ch0 config cleared. | V |
| ffa11720 | - | 122 | `PPI_Enable` | Enables PPI0 transmit and DMA1 ch0 for the current job. | V |
| ffa1179a | - | 62 | `PPI_Disable` | Disables PPI0 and DMA1 ch0. | V |
| ffa116b8 | - | 44 | `PPI_GetTransferCount` | Reads the DMA1 ch0 current count (bytes already sent). | V |
| ffa117d8 | - | 66 | `PPI_InitPPITransferForBu` | Programs PPI0 control and count for a buffer send. | I |
| ffa1181a | - | 98 | `PPI_InitMemory2PPITransf` | Programs DMA1 ch0 (memory -> PPI0) descriptors for the output buffer. | V |
| ffa1187c | - | 80 | `PPI_SetupTransferLinear` | Sets up a linear memory-to-PPI0 transfer of the whole output. | I |
| ffa118cc | - | 66 | `PPI_SetupTransfer` | Wrapper used by `SPI_TransferStart`. | V |
| ffa11910 | - | 82 | `TogglePPITransfer` | Toggles PF3 (FIO0_FLAG_T bit 3): one "16 lines ready" pulse to the BF547; counts `g_readReq`. | V |
| ffa11962 | - | 36 | `ClearPPITransfer` | Clears PF3. | V |

### 2.10 Compiler runtime

| Core A | Core B | Size | Name (map, 24-char truncated) | What it does | Ev. |
|---|---|---|---|---|---|
| feb12b00 | feb19908 | 130 | `__div32` | Compiler runtime: signed 32-bit divide. | V |
| feb12b88 | feb19990 | 104 | `__div_u32` | Runtime: unsigned divide. | V |
| feb12bf0 | feb199f8 | 174 | `__divrem_s32` | Runtime: signed divide with remainder. | V |
| feb12ca0 | feb19aa8 | 126 | `__divrem_u32` | Runtime: unsigned divide with remainder. | V |
| feb12d20 | feb19b28 | 304 | `__udivdi3` | Runtime: 64-bit unsigned divide. No direct call, but reached through its inner label from feb133d2 / feb1a182. | V |
| feb12e50 | feb19c58 | 66 | `__float32_to_int32_round` | Runtime: soft-float to int. | V |
| feb12e98 | feb19ca0 | 66 | `__float32_to_unsigned_in` | Runtime: soft-float to unsigned. | V |
| feb12ee0 | feb19ce8 | 76 | `__int32_to_float32` | Runtime: int to soft-float. | V |
| feb12f30 | feb19d38 | 64 | `__unsigned_int32_to_floa` | Runtime: unsigned to soft-float. | V |
| feb12f70 | feb19d78 | 256 | `__float32_sub` | Runtime: float subtract (`__float32_add` 2 bytes in). | V |
| feb13070 | feb19e78 | 214 | `__float32_div` | Runtime: float divide. | V |
| feb13148 | feb19f50 | 312 | `__float32_mul` | Runtime: float multiply. | V |
| feb13280 | feb1a088 | 48 | `__lshftli` | Runtime: 64-bit shift. | V |
| feb132b0 | feb1a0b8 | 122 | `__rem32` | Runtime: signed remainder. | V |
| feb13388 | feb1a138 | 94 | `__divmult_s32` | Runtime helper: multiply/divide. | V |
| feb12b00 | feb19908 | 0 | `__div_s32` | Alias label inside `__div32`. | V |
| feb12b88 | feb19990 | 0 | `__udiv32` | Alias label inside `__div_u32`. | V |
| feb12d22 | feb19b2a | 0 | `__divrem_u64` | Alias label inside `__udivdi3`. | V |
| feb12f72 | feb19d7a | 0 | `__float32_add` | Alias label inside `__float32_sub`. | V |
| feb132b0 | feb1a0b8 | 0 | `__rem_s32` | Alias label inside `__rem32`. | V |

### 2.11 Core B specifics

- Core B runs only `Task_TaskInterpolation` and `Task_Idle`; it has no SPORT task and no command handlers. [V]
- Core B's loop is `IM_WaitForJob` (waits for the event posted by `IM_StartSlave`) -> `IM_GetCurrentJob` (reads the job core A copied to shared L2) -> `StartInterpolation`. [V]
- `COREB_Supplemental` (ff611a30) is core B's supplemental-interrupt ISR: `g_CoreStatus` bit 0 -> `IM_StartSlave`; bit 2 -> `RI_Start` (LUTs ready). Core A raises it with `CoreStatusNotifySlave`. [V]
- Both cores report finished lines into `g_CoreStatus` (+0x3c A, +0x40 B); core A's `IP_GenerateReadRequests` uses the smaller count, so the BF547 is only told about lines both stripes have finished. [V: `IP_FinishLines` stores its count, then passes min(+0x3c, +0x40) to `IP_GenerateReadRequests`]

### 2.12 Data symbols (bf0)

| Address (A / B) | Size | Name | Content |
|---|---|---|---|
| feb000c8 / - | 156 | `g_pSportNetFunctions` | Command table, 13 x {u32 cmd, handler, u32 payload length}, terminated by cmd 0xff (section 6). [V] |
| feb00248 / feb03100 | 144 | `g_L2TransferL3L1` | Per-core context ("ctx"): stripe mode +0x54, sensor size +0x56/+0x58, x-range, raw line width +0x60, L1 bases +0x14/+0x18, LUT pointers +0x1c..+0x2c, job buffer addresses. [V] |
| feb002d8 / feb03190 | 2832 | `g_L2Parameter` | Processing parameters ("L2"): flag word +0, LUTS-derived tables, settings-derived fields (section 5). [V] |
| feb00de8 / feb03ca0 | 56 | `g_ProcessingTimings` | 14 u32 tick counters, one per stage (section 3). [V] |
| feb00e44 / feb03cdc | 112 | `g_ArchiveEntries` | 7 cached 16-byte PWAD directory entries. [V] |
| feb00ee0 / - | 64 | `g_RcvBuffer` | SPORT receive frame. [V] |
| feb00f24 / feb03d5c | 548 | `g_lf` | LENS header copy. [V] |
| feb01148 / feb03f80 | 620 | `g_lr` | Current LENS record. [V] |
| feb00050, feb00088 | 56, 28 | `g_L1SourceDescriptor`, `g_PPI1Descriptor` | DMA descriptors (MDMA window copy, PPI1 RAW receive). [V] |
| feb000b0..feb000c4 | 4 each | `bInitPPI`, `bPPIOwner`, `bPPITransferRunning`, `iLineReq`, `FrameCount`, `InterpolationResult` | Output-side state. [V names; use I] |
| feb00e20 | 26 | `Aoi` | Area-of-interest (raw pass-through) parameters. [I] |
| feb1e010 | 84 | `g_CoreStatus` | Shared: notification bits, error and state words, line counters. Read by `SPI_GetStatus`. [V] |
| feb1e064 | 68 | `g_CurrentProcessingSetti` | Shared: current job (37-byte settings + buffer addresses). [V] |
| feb1e0a8 | 956 | `g_ProcessingList` | Shared: job ring, 14 x 68 bytes + header. [V] |
| feb1e464 | 960 | `g_FastPreview` | Shared: fast-preview state/line buffer. [I] |

## 3. Pipeline: stages, flags, arithmetic and bit widths

### 3.1 Flag word and timing slots

`Set` writes a flag word at L2+0 by output kind; `Run` tests one bit per stage and adds the stage's tick delta into `g_ProcessingTimings[slot]` (the BF547's labels for slots 0..12 are at BF547 0xf5b84). [V]

| Kind (`SetStructParameter`) | Settings Format byte | Flags | Bits |
|---|---|---|---|
| 0 | 2 = DNG | 0x3407 | 0, 1, 2, 10, 12, 13 |
| 1 | 3 = JPEG | 0x17ff | 0..10, 12 |
| 2 | 0 = Raw (1 = RawTotal leaves the kind unchanged). Never reaches `Run` in 1.216, because `StartInterpolation` sends Format 0/1 to the pass-through | 0x1401 | 0, 10, 12 |

| Order | Bit | Stage | Function(s) | Slot | Data after the stage |
|---|---|---|---|---|---|
| frame | 10 | DualOutput | `CorrectionDualOutput` (DP1 only, L2+0x840 >= 0) | 1 | 14-bit Bayer, in place in SDRAM |
| frame | 0 | Blemish | `LoadBlemishL1`, `CorrectionBlemishes` (raw and black frame) | 0 | 14-bit Bayer, in place |
| block | - | LoadL3L1 | `L3L1_Get` | 2 | 16-bit Bayer in L1 |
| block | 1 | Shading | `Process_Shading` (gains from WREF x LENS, black frame if present) | 3 | 14-bit Bayer |
| block | 2 | Blinker | `LMBlinkerSuche000` -> `PunktDefektKorrektur000` | 4 | 14-bit Bayer |
| block | 13 | DNG noise | `Process_DNGNoise` | 13 | 14-bit Bayer |
| block | 3 | WhiteBalance | `Process_WB` | 5 | 14-bit Bayer |
| block | 4 | InterpolationGreen | `GreenInterpolationWithCo` | 6 | 14-bit (format 2: three 16-bit planes) |
| block | 6 | Noise | `Process_Noise` | 7 | 14-bit planes |
| block | 7 | Sharp | `Process_Sharpness` | 8 | 14-bit planes |
| block | 5 | InterpolationRedBlue | `ASMRedBlueInterpolation1` | 9 | 14-bit RGB planes |
| block | 8 | ColorMatrix | `ExecuteColorMatrix_14FM1` -> `ASMExecuteColorMatrix_10` | 10 | 11-bit -> tone LUT -> RGB888 (format 3) |
| block | 9 | ConvertYCrCb | `Process_FPGA_YCrCb` / `Process_FPGA_Y` | 11 | YCbCr 4:2:2, 8-bit, MCU order (format 4) |
| block | - | SaveL1L3 | `L3L1_Put16Bit` / `Put16BitRGB` / `Put3rgb` / `Put3yycrcb` by format 1/2/3/4 | 12 | SDRAM output buffer |

Before the block loop, the JPEG path copies the selected tone LUT (L2+0x7a4 -> L1, pointer L2+0x7a8) and the 36-byte matrix pair (L2+0x7ac -> L1 L2+0x7b0) into L1 and runs `LoadAndModifySharpnessDa`; if bit 6 or 13 is set it runs `CalculateNoiseParameter`. After each block, `IP_FinishLines` is called with the block's line count scaled by resolution code (0: x1, 1: x3/4, 2: x1/2, 3: x1/3, 4: x1/4). [V]

### 3.2 What the DNG gets vs what only the JPEG gets [V]

| Stage | DNG (16-bit Bayer, `L3L1_Put16Bit`) | JPEG |
|---|---|---|
| Dual-output seam correction (if settings byte 0x15 bit 0) | yes | yes |
| Blemish (defect list) correction | yes | yes |
| Flat-field shading (WREF) and lens vignetting/colour shading (LENS, bit 12) | yes | yes |
| Blinker (hot-pixel) correction | yes | yes |
| DNG noise filter (bit 13) | **yes** | no |
| White balance, demosaic, noise, sharpening, matrix, tone LUT, YCbCr | no | yes |

So the DNG data is not "raw": it is corrected, flat-fielded and lightly denoised 14-bit Bayer data. The 8-bit DNG compression is done afterwards on the BF547 (BF547 side, from the BF547 analysis). Format 0/1 jobs ("Raw"/"RawTotal") bypass `Run` completely (`StartInterpolation_Aoi`: line copy, no correction). [V]

### 3.3 Arithmetic per stage

- **RAW input.** PPI1 receives 16-bit samples (14-bit data) from the FPGA; black level per ISO from LUTS (44..624). [V]
- **Shading** (`Process_Shading`): `out = blk + ((in - blk [- blackframe]) * g) >> 13`, clamp 0..0x3fff. `g` is Q13 (8192 = 1.0) from the WREF grid (converted at load time from Q15 white levels to 2^28/v) multiplied with the lens tables, interpolated per pixel by `CalculateWhiteRefBlock1`. Mode 2 (black buffer present, settings byte 8 != 0xff) subtracts the dark frame. [V for the formula; the per-pixel interpolation is I]
- **DNG noise** (`Process_DNGNoise`): same-colour smoothing on the CFA with [1 2 1]/4 or [1 2 2 2 1]/8 (two passes), then per pixel `d = |smooth - orig|`, weight from a byte LUT indexed by `orig >> 6` (at param+0x320), `w = (d * lut) >> 4`; if `w < T` the output is `(orig*(T - w) + smooth*w) >> S` (T = param+0x20, S = param+0x24), else the original pixel stays. 16-bit signed arithmetic. [V for the operations; the role of the LUT as a level-dependent noise model is I]
- **White balance** (`Process_WB`): `out = blk + ((in - blk) * g) >> 14`, clamp 0..0x3fff; `g` is u16 Q14 (0x4000 = 1.0) taken unchanged from settings bytes 0xf/0x11/0x13 (W[L2+0x230/0x232/0x234]); the middle gain is applied to two Bayer sites (the greens). [V formula; R/G/B order I]
- **Demosaic** (`GreenInterpolationWithCo`, `ASMRedBlueInterpolation1`): directional green interpolation with colour-difference correction, then R and B from colour differences (`ASMRedBlueAndGreenDiffer`, saturating 16-bit). Exact gradient rules not decoded. [I]
- **Noise** (`Process_Noise`): edge-adaptive smoothing of luma/colour-difference planes with Gaussian/box kernels of size 3..21 chosen by the ISO parameters. [I]
- **Sharpening** (`ASMUMGauss3LUT`): unsharp mask, `detail = in - Gauss3x3(in)`, `out = clamp(in + LUT[detail], 0..0x3fff)` with the 2050-entry s16 curve for the ISO, scaled by mode 1..7 (>>2, >>1, x1, x2, x4, x1.5, x3; clamp +-2048). Mode 0 or >7: stage skipped. [V]
- **Colour matrix + tone curve** (`ASMExecuteColorMatrix_10`, bf0 0xffa00f00): per pixel, three 16-bit inputs; subtract offset [arg+0x14] with saturation, clamp at 0; choose matrix 0 if G <= R, else matrix 1 (the pair's second 3x3, +18 bytes); `v = (sum in * c) >> 16`, coefficients s16 Q13, clamp **0..0x7ff (11 bits)**; then **8-bit = LUT[v]** with byte loads from a 2048-byte tone LUT; the three bytes are stored as packed RGB888 in L1. This is the function that table 1 calls `ExecuteContrast_11LUT8_*`: **11-bit in, 8-bit out confirmed**. [V] The 8-bit RGB goes next to `Process_FPGA_YCrCb` (JPEG) or, if bit 9 were clear, to `L3L1_Put3rgb`. Resolution codes 1..4 use the L2 C variants of `ExecuteColorMatrix_14FM1`, which resample while applying the same matrix and LUT. [V for the dispatch; the resampling ratios per variant are I]
- **YCbCr** (`Process_FPGA_YCrCb`, bf0 0xffa03090): Q14 coefficients Y = (4899 R + 9617 G + 1868 B) >> 14; Cb = (-2765 R - 5427 G + 8192 B) >> 14 + 128; Cr = (8192 R - 6860 G - 1332 B) >> 14 + 128 (JFIF/BT.601 full range). Chroma is averaged over horizontal pixel pairs (4:2:2). Output is written in JPEG MCU order: 256-byte MCU = Y0[8x8] Y1[8x8] Cb[8x8] Cr[8x8] for a 16 x 8 pixel area. [V] The MCU order and the name ("FPGA") mean the stream feeds a hardware JPEG encoder, not the BF561. [I]
- **Mono.** Saturation setting 5 selects the mono matrix (pair 10, luma weights); setting 6 becomes 2 with the mono flag L2+0x79c, which makes the YCbCr stage call `Process_FPGA_Y` (Y only). [V]

## 4. Data flow and DMA windows

1. **LUT archives** (once after boot): BF547 sends cmd 7 `TransferArchive` with the archive index; the data arrives over SPI (BF561 = slave, DMA2 ch4, byte-wide 2D) into `IM_GetLutSpace(index)`: 0 = CCD at 0x0bd00000 (the camera's factory CCDDATA, else luts.ar CCD), 1 = PROCESS at 0x0b800000. cmd 8 `TransferArchiveDone` -> `RI_Start` -> both cores run `InitInterpolation(...,0)` -> `Init` -> the loaders (section 7). [V; which archive the BF547 sends is from the BF547 analysis]
2. **RAW in**: cmd 3 `SetNextImage(idx)` -> `Sensor_InitTransfer(IM_GetRawBuffer(idx), width, 3516)` + `Sensor_Enable`. PPI1 (CONTROL 0xb90c, external frame sync, COUNT = width-1, FRAME 3516, DELAY 3) with DMA1 ch1 (descriptor mode, CONFIG 0x473a, 32-bit words, X = width/2) writes the stripe pair (DP1 2368 px, DP2 3028 px per line, 16 bit per pixel) into SDRAM raw buffer idx (idx x 0x1450000). A dark frame can go into another buffer (settings byte 8). [V]
3. **Job**: cmd 4 `AppendSettings` -> `IM_AppendItem` -> `g_ProcessingList` (shared L2). Core A's task pops it, copies it to `g_CurrentProcessingSetti` and notifies core B. [V]
4. **Frame passes** work directly on the SDRAM raw buffer with 2D-DMA windows (`DMACopyWindow`/`DMACopyBackWindow`). [V]
5. **Block loop**: `L3L1_Get` DMAs a (stripe width + border) x (32 + border) window of the raw buffer (and of the black frame) into `g_MemL1A/B`; all stages run in L1 with ping-pong buffers laid out by `InitL1MemoryProcessing`; the Put function DMAs the result into the output buffer at 0x0a280000. [V for the calls and buffers; block height 32 is from `Init` (I for whether every stage uses it)]
6. **Output**: cmd 5 `TransferStart` sets up PPI0 transmit with DMA1 ch0 from the output buffer. As lines finish, `IP_GenerateReadRequests` keeps 160 lines of margin and toggles PF3 once per 16 lines; the BF547 EPPI reads the data. cmd 6 `TransferStop` closes it. [V]
7. **Fast preview** (playback zoom): cmd 0x0c renders RGB888 from a raw buffer into `g_FastPreview` and sends it over SPI. [I for details]

## 5. Settings structure (37 bytes, cmd 4) and where it goes

Byte layout from the BF547 side (names from the BF547 analysis); destinations verified in `SetStructParameter` / `Set` / `IM_AppendItem` / `SPI_AppendSettings`.

| Byte | Field (BF547) | BF561 destination and use |
|---|---|---|
| 0..3 | "3141" magic | not checked by the BF561 [I] |
| 4 | Format: 0 Raw, 1 RawTotal, 2 Dng, 3 Jpg | `StartInterpolation` routing; kind L2+4 (Dng -> 0, Jpg -> 1, Raw -> 2) [V] |
| 5 | JPEG resolution 0..4 | L2+8; output size, matrix variant, line scaling [V] |
| 6 | bCheck | DP1: job queued only if 0 (otherwise only the size answer); DP2 ignores it [V] |
| 7 | raw buffer index | job +0x2c = idx x 0x1450000 [V] |
| 8 | black-frame buffer index, 0xff = none | job +0x30; shading mode 1 (none) or 2 (subtract) [V] |
| 9 | ISO code | ISO index = max(b, 4) - 4 -> L2+0x78; b == 1 -> index 0 and L2+0x7a0 = 1 (second tone-LUT family) [V] |
| 0xa | contrast | L2+0x790: tone-LUT index 0..4 [V] |
| 0xb | saturation | L2+0x798 -> matrix 0..4, 5 = mono matrix, 6 = mono Y-only [V] |
| 0xc | sharpness | L2+0x65c: selects per-ISO sharpening mode and noise params [V] |
| 0xd | noise (= 2) | not read by `SetStructParameter` [I] |
| 0xe | colour space | L2+0x78c: tone-LUT and matrix group [V] |
| 0xf, 0x11, 0x13 | WB gains, u16 Q14 | W[L2+0x230/0x232/0x234] [V] |
| 0x15 | bRawCorrections, bit 0 | L2+0x840 = 2 (dual-output correction on) or -1 [V] |
| 0x16 | lens code | L2+0x9bc -> LENS record [V] |
| 0x17 | nMode u16 | L2+0xc [V; meaning I] |
| 0x18 bit 7 | (inside nMode) | L2+0x9d0 [V; meaning I] |
| 0x19..0x1e | WB mode/temp/preset, WSetActiv, Mwb, Flash | not used by the BF561 [I] |
| 0x20 | (aperture byte, inside Av) | s8 -> L2+0x9c0, used by the lens-shading selection [V copy; meaning I] |
| 0x1f/0x21/0x23 | Av/Bv/Tv u16 | not used otherwise [I] |

The 39-byte answer (from `GetImageDimensions`) gives width, height and the stripe widths; the BF547 merges both DSPs' answers into the 23-byte `TransferStart` payload (width, height, stripe widths, DMA shift). [V for the call; field names from the BF547 side]

## 6. BF547 <-> BF561 messages

- **Transport**: 64-byte frames over SPORT0 (16-bit words). Frame: u32 tick, length, command, XOR checksum (byte 6), payload from byte 7. Task_NetSlave dispatches through `g_pSportNetFunctions` and answers with a frame of the same shape. On the BF547, SPORT2 talks to DP1 and SPORT0 to DP2. Bulk data (boot LDR, LUT archives, fast preview) uses SPI; image data uses PPI. [V on the BF561 side]

| Cmd | Handler | Payload | Purpose |
|---|---|---|---|
| 0 | `SPI_GetID` | 0 | Identify |
| 1 | `SPI_GetStatus` | 0 | Status poll (42-byte answer) |
| 2 | `SPI_AccessMem` | 12 | Debug peek/poke (debug shell only) |
| 3 | `SPI_SetNextImage` | 1 | Arm RAW receive into buffer n |
| 4 | `SPI_AppendSettings` | 37 | Queue a job, answer the output geometry |
| 5 | `SPI_TransferStart` | 23 | Start output transfer |
| 6 | `SPI_TransferStop` | 0 | Stop output transfer |
| 7 | `SPI_TransferArchive` | 9 | Receive a LUT archive over SPI |
| 8 | `SPI_TransferArchiveDone` | 0 | LUTs complete -> start |
| 0x0a | `SPI_ReadMem` | 12 | Debug bulk read |
| 0x0b | `SPI_GetTmings` | 0 | Stage timings (DP1 only) |
| 0x0c | `SPI_FastPreview` | 26 | Playback preview render |

## 7. LUT loading and in-memory formats

Full byte-level layouts are in `docs/luts-formats.md`; this is the in-memory result. [V unless marked]

| Loader | Source | Result in memory |
|---|---|---|
| `LoadVignettingDataL3` | PROCESS/LENS (id 0x13) | Header (548 B, version 10) -> `g_lf`; 624 B -> L2+0x8a0; pointers L2+0x9ac (lens records), +0x9b0 (polynomial sets), +0x9b4 (triplets), +0x9b8 (colour-shading tables). Per job `GetVignettingData_T` copies the 620-byte lens record into `g_lr`. |
| `LoadLutDataL3` | PROCESS/LUTS (id 0x11) | Requires version 13. Copies the header-area parameter blocks to L2: ISO table (count L2+0x88, black levels L2+0xe0, two per-ISO arrays), noise params [sharp][ISO] L2+0x238/+0x23c base tables, modes L2+0x260, strengths for W[L2+0x264/0x266], sharpening-mode table L2+0x658 base, dual-output params L2+0x7c8 and factors L2+0x83c, pointers to the tone LUTs, matrices, sharpening tables (L2+0x54c), dual-output row table (L2+0x884). |
| `SetLutL3` | LUTS tone LUTs | L2+0x7a4 = LUTS + 0xcf8 + 2048 x (10 x [0x7a0] + 5 x [0x78c] + [0x790]); u8[2048], index = 11-bit matrix output. |
| `SetMatrixL3` | LUTS matrices | L2+0x7ac = LUTS + 0xb44 + 36 x idx; idx = 10 (mono) if [0x794] == 5 else 5 x [0x78c] + [0x794]; two s16 Q13 3x3 per entry (G <= R / G > R). |
| `LoadISODataL1` | L2 ISO table | For ISO index L2+0x78: black level -> W[L2+0x7c], two per-ISO values -> L2+0x80, +0x84. |
| `LoadBlemishDataL3` | CCD/BLEMISH (id 0x01) | Length -> `LoadBlemishDataL3_len`; descriptor (counts and pointers to the point, column, row and cluster lists) in L2 (+0x10/+0x14). The lists stay in SDRAM and are walked by `CorrectionBlemishes`. |
| `LoadShadingDataL3` | CCD/WREF (id 0x02) | 44-byte header -> L2+0x4c (version 3); data pointer L2+0x40; in modes 1 and 3 the u16 166 x 111 x 4 grid is converted in place, Q15 white level -> Q13 gain `2^28 / v`. |
| `LoadAndModifySharpnessDa` | LUTS sharpening tables | s16[2050] for the ISO, scaled by mode, clamped +-2048, into L1. |

Unused by the BF561: CCD/LIN (id 0x03), PROCESS/GAINMAP (0x12, identical to WBPARAM), both CREATE files, the DNG matrices (BF547 only), the ICC profiles and WBPARAM (BF547 only, not sent).

## 8. DP2 (bf1) differences

| Item | DP1 (bf0) | DP2 (bf1) | Ev. |
|---|---|---|---|
| Stripe modes (core A / B) | 3 / 4 | 1 / 2 | V |
| Raw line width (PPI1, `Init`) | 2368 | 3028 | V |
| Raw pass-through copy per line | 2304 of 2368 px | 2964 of 3028 px | V |
| `SPI_GetTmings` (cmd 0x0b) | present | absent | V |
| `SPI_AppendSettings` | queues only if bCheck == 0 | always queues | V |
| `SPI_TransferStart` | byte count as given | divided by 8 when Format == 3 (JPEG); meaning unknown | V / I |
| `ImageSettings` data symbol | - | 0xfeb00ea8 (68 B), used by `Task_TaskInterpolation` | V |
| `CorrectionDualOutput` | runs (modes 3/4) | code present, condition false | V |
| Data symbols | `g_L2Parameter` 0xfeb002d8, `g_ArchiveEntries` 0xfeb00e44 | 0xfeb002e8, 0xfeb00e34 | V |
| `Run`, all stages, loaders | - | same call sequence, byte-identical loaders | V |

Most bf1 function addresses are shifted by a few bytes relative to bf0 because the SPI handlers differ in size; use `bf1.map` table 0 for exact addresses.

## 9. Safety-relevant observations

- **No persistent storage writes.** No code addresses the async memory banks (0x20000000..0x2fffffff) or any flash controller; the LUTs live only in SDRAM. [V by scanning all MMR and constant addresses]
- **No sensor timing generation.** PPI1 is receive-only with external frame sync from the FPGA; `Sensor_Enable/Disable` only toggle the PPI1 and DMA enable bits. Sensor clocks, exposure and readout are not controlled here. [V]
- **No shutter, power or reset control.** The only GPIO driven is PF3 (output-ready handshake). The BF561s are powered and reset by the BF547 (from the BF547 analysis). No watchdog is enabled. [V for the BF561 side]
- **SPI is slave-only.** It receives archives and sends the fast preview. [V]
- **Debug commands** 2 (`AccessMem`, writes any BF561 address) and 0x0a (`ReadMem`) exist; they affect only BF561 memory. [V]
- **Failure mode.** If a LUT file fails validation, `InitInterpolation` latches the error code in `g_CoreStatus` and spins; the DSP then processes no jobs. A malformed LUTS (wrong version, bad sizes) therefore stops image processing but cannot damage hardware. [V for the spin; consequence I]
