# MBTI

MIDI-Based Tokenization Initiative

## MIDI to C · MIDI 归一到 C

| Language / 语言 | Offline tool / 离线工具 |
| --- | --- |
| English | [MIDI to C](./midi-to-c.en.html) |
| 简体中文 | [MIDI 归一到 C](./midi-to-c.zh-CN.html) |

Download either HTML file from GitHub and open it in your browser. Select a MIDI file and its original tonic, or try a built-in example. All processing stays on your device.

下载任一 HTML 文件后，用浏览器打开。选择 MIDI 文件和原曲主音，或直接运行内置示例。文件在本机处理。

| Export mode / 导出方式 | Result / 输出 |
| --- | --- |
| `sparse` | JSON piano roll with 128 fixed pitch rows and optional onset/hold channels. 固定 128 个音高行，可选起音、延音双通道。 |
| `time` | Python note intervals and a two-channel `motif` ordered from highest to lowest pitch. 从高音到低音排列的独立音符区间，以及起音、延音双通道 `motif`。 |

In `time` mode, the two-bar example produces a `2 × 25 × 96` motif at 12 steps per quarter note.

在 `time` 模式下，内置的两小节示例按每个四分音符 12 格导出，形状为 `2 × 25 × 96`。
