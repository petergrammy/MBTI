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

## Python API

From the cloned repository, install the package with Python 3.10 or later.
在仓库根目录运行以下命令安装。发行包名为 `mbti-midi`，Python 导入名为 `mbti`。

```bash
python -m pip install .
```

The included `two-bar.mid` is the synthetic two-bar fixture used by the web demo.
以下示例使用与网页版相同的两小节测试 MIDI，可在仓库根目录直接运行。

```python
from mbti import encode_midi, list_tracks

print(list_tracks("two-bar.mid"))
result = encode_midi("two-bar.mid", tonic="D", mode="time")
print(result.intervals[0])   # [[6, 9], [15, 18], [54, 57]]
print(result.top_midi)       # 84
print(result.motif.shape)    # (2, 25, 96), NumPy uint8
result.save("motif.py")

fixed = encode_midi("two-bar.mid", tonic="D", mode="sparse", split=True)
print(fixed.array.shape)     # (2, 128, 384)
fixed.save("roll.json")
```

| Argument | Meaning / 含义 |
| --- | --- |
| `source` | MIDI file path, bytes, or an open seekable binary stream at its beginning. 支持文件路径、原始字节、可定位的二进制文件流。 |
| `tonic` | Original tonic, default `"C"`. Accepts `"D"`, `"F#"`, `"Bb"` and Unicode accidentals. 手动指定原曲主音，保留调式。 |
| `mode` | `"sparse"` (default) uses 128 ascending pitch rows. `"time"` uses descending rows within the selected pitch range. |
| `steps_per_quarter` | Positive integer. Defaults to 48 for sparse and 12 for time. 每个四分音符的格数。 |
| `track`, `channel` | Optional 1-based selectors as shown by `list_tracks`. Omit both to merge all pitched parts. MIDI percussion channel 10 is excluded. |
| `split` | Sparse only. Set to `True` for separate onset/hold channels. `time` always exports both. |

`time` stores half-open note intervals first. Accessing `result.motif` materializes a new NumPy array, so batch jobs can read `result.intervals` without building a dense tensor. MIDI pitch for row `r` is `result.top_midi - r`. The final bar is padded using the MIDI meter; sparse ends at the last note release.

批量处理时可逐首指定主音，只读取 `intervals` 或保存结果。延音按松键时间计算；缺少松键的音符在轨末结束，数量可从 `repaired_notes_in_file` 读取。

```python
from pathlib import Path
from mbti import encode_midi

output = Path("encoded")
output.mkdir(exist_ok=True)
for path, tonic in [(Path("two-bar.mid"), "D")]:
    encode_midi(path, tonic=tonic, mode="time").save(output / (path.stem + ".py"))
```

Run the regression tests from the repository root with `python -m unittest -v test_mbti`.
