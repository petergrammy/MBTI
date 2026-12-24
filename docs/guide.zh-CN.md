# MBTI 0.2.0 使用指南

[返回首页](../README.md) · [English](guide.en.md) · [中文离线页](../midi-to-c.zh-CN.html)

## 在浏览器中工作

下载并打开 HTML。文件在本机处理，无需服务器。

1. **打开作品。** 选择 MIDI，或点击「打开曲库或动机 JSON」导入 `曲目.json` 或单首动机。曲库用原编号浏览。播放只用已有的 MIDI 事件和内置钢琴采样。
2. **确认调式。** 点「匹配调式」，在原调下选音轨和小节。可以点卷帘上的音符或直接指定十二个主音之一，包括片段未出现的主音。程序预选所有无外音调式。可手动增减，允许经过音。若都不适合，可清空并只确认主音。蓝色标出主音，橙色标出至少一种已选调式的外音。
3. **保留决定。** 点确认才会写入当前会话。可以撤销，重新自动分析会保留已确认的判断。切换文件后在同一会话重新打开可恢复。关闭网页前请导出分析 JSON。导入时校验文件摘要、声部和范围。缺少文件摘要的旧版分析需重新确认。
4. **导出动机。** 展开「四小节动机」。选择 Top、可选 Root 和起始小节。长曲先点「打开此选段」再确认调式。分轨和仅旋律 MIDI 保留原调。动机 JSON 同时保存原调事件、标签、力度与数组。若已在完整四小节的全部音轨上确认主音，可只将数组移到 C。
5. **使用原有导出。** 左侧移调控件独立作用于试听和 sparse、time 导出。点「应用到移调」可填入当前主音。该操作不改写原文件。任意长度的 MIDI 仍可用原有两种导出。

## 在 Python 中处理自己的四小节 MIDI

安装方式见首页。使用一份匀速、4/4、恰好四小节的分轨文件，含名为 Top 和 Root 的音轨。只有旋律时允许空 Root。单一未命名的有声音轨可当作 Top。

```python
from dataclasses import replace
from mbti import (
    analyze_tonality, confirm_tonality, encode_motif, read_midi,
    select_motif, write_motif,
)

score = read_midi("four-bars.mid")
motif = select_motif(score)
print(analyze_tonality(motif)["candidates"][:3])

tonic = input("Tonic (C, D, Bb, F#...) ")
print(analyze_tonality(motif, tonic=tonic)["compatibleModes"])
modes = input("Confirmed modes (comma-separated, blank for tonic only) ")
choice = [name.strip() for name in modes.split(",") if name.strip()]
label = confirm_tonality(motif, tonic, choice)
reviewed = replace(motif, tonality=label)
original = encode_motif(reviewed)
normalized = encode_motif(reviewed, transpose_to_c=True)
print(original.roll.shape, normalized.velocity.shape, normalized.shift)
write_motif(reviewed, "reviewed-parts.mid")
write_motif(reviewed, "reviewed-top.mid", top_only=True)
```

- 若有多个未命名轨道，先用 `list_tracks` 查轨号与通道。例如 `select_motif(score, tracks={"top": (3, 2), "root": (2, 1)})`。轨号和通道从 1 开始，跳过第 10 通道。较长文件还需给出 `span=(0, 16 * score.ppq)` 这样的原始 tick 区间。
- 四小节片段按每拍 12 格舍入。跨界音截断并记录在 `carried_in`、`carried_out`，左边界重新起音。同轨可有异音重叠，同音冲突会报错。`read_midi` 保留原始力度、速度、拍号和控制消息。`write_motif` 输出固定速度的音符、力度及拍号，原控制消息不随片段重放。
- `roll` 为 `uint8[2,2,128,192]`，依次是 Root / Top、起音 / 延续、绝对 MIDI 音高、时间。`velocity` 为 `uint8[2,128,192]`，只在起音格有值。空 Root 全零且 `has_root=False`。主音移至 C 时保留调式和相对音程，越过 0–127 会报错。用 `replace` 改动已有音符会让旧标签待复核。
- `analyze_tonality` 接收 MIDI 路径、字节、二进制流、Score、Motif 或事件字典。`scope={"tracks": ["Top"], "start": 0, "end": 48}` 可限定动机第一小节。对 Score，起止单位改用原始 tick。分析结果是候选排序，不代表概率。
- 支持自然大调、多利亚、弗里几亚、利底亚、混合利底亚、自然小调、洛克里亚和和声大调。英文标识见[调式表](../mbti/scales.json)。`confirm_tonality` 省略 modes 会接受全部无外音项，传空列表只确认主音，传列表确认自己的选择。多选时单值字段 `mode` 为 null，完整选择在 `modes` 中。用 `normalize_tonality(report, midi_hash=score.midi_hash)` 读取网页分析，核对确认状态、范围与 `stale` 后再使用。

## 读取和验证曲库

```python
from mbti import encode_motif, open_library, validate_library

path = "MBTI_Library"
print(validate_library(path))
library = open_library(path)
for song_id, entry in library.items():
    parts = encode_motif(entry.motif)
    print(song_id, entry.title, parts.has_root, entry.motif.tonality)
```

目录和 ZIP 包含 `曲目.json`、`分轨/`、`仅旋律/`、`编码.npz` 与 `SHA256.json`。`open_library` 按原编号读取，`validate_library` 校验清单、事件、起止、力度和张量。只提供曲目 JSON 或单独的动机 JSON 时，只能检查事件与标签结构，无法独立核实原 MIDI 或附件，数组从事件重新编码。

曲目 JSON 是记录列表。每条至少提供整数 `id`、`title`、`bpm` 和非空 `top`，可另含 `root`、`tonality`。事件为 `[pitch, start, end, velocity]`，含起格，不含止格。Root 指低声部。调性主音用 `tonic` 表示，C 为 0。录音摘要与 MIDI 摘要分别使用 `sha256` 和 `midiHash`。
