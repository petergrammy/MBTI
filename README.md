# MBTI

MIDI-Based Tokenization Initiative · 0.3.0

[English guide](docs/guide.en.md) · [中文指南](docs/guide.zh-CN.md) · [Python API](#python-api)

**0.3.0** brings the four-bar MIDI editor and grid quantization to the offline tools. Compare a local recording with Root and Top, preview timing changes, and apply them to a copy of the score. The Python API uses the same grid and alignment rules.

**0.3.0 新增 MIDI 校订室与贴网格。** 可在钢琴卷帘窗中编辑 Top 和 Root，载入本地原曲同步对照，预览逐音改动后再应用。Python API 和网页采用相同的网格与对齐规则。

## Offline tools · 离线工具

| Language / 语言 | Analyze, edit and encode / 分析、校订与编码 | Edit directly / 直接校订 |
| --- | --- | --- |
| English | [MIDI to C](./midi-to-c.en.html) | [MIDI editor](./midi-editor.en.html) |
| 简体中文 | [MIDI 归一到 C](./midi-to-c.zh-CN.html) | [MIDI 校订室](./midi-editor.zh-CN.html) |

Download one HTML file and open it locally. Each file works offline. In MIDI to C, click **MIDI editor** to edit the selected phrase. **Apply & return** sends the current score back to the converter. Export a JSON backup to keep a whole editing session.

下载其中一个 HTML 文件，用浏览器打开即可。主页点击**MIDI 校订室**进入当前选段，**应用并返回**将当前曲目的校订稿带回主页。多首进度请在校订室里备份为 JSON。原曲、曲库与草稿均留在本机。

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

## Four bars and tonality · 四小节与调式

```python
from mbti import read_midi, analyze_tonality

score = read_midi("two-bar.mid")
result = analyze_tonality(score)
print(result["candidates"][:3])
print(analyze_tonality(score, tonic="D")["compatibleModes"])
```

The bundled example lasts two bars. Four-bar examples in the guides use a file that you supply. A candidate score ranks possibilities. Only a user decision confirms a tonic or a mode. Keep your recordings, catalogs and saved decisions on your own device.

内置示例只有两小节，可用于调式分析。四小节功能请按指南导入自己的文件。算法排名仅供参考，指定主音后会预选所有无外音的调式，允许改选或只确认主音。仓库和安装包均不附带研究曲库。

| API | Use · 用途 |
| --- | --- |
| `read_midi`, `list_tracks`, `encode_midi` | Source ticks, tracks, sparse and time formats · 原始事件、选轨和原有两种编码 |
| `select_motif`, `encode_motif`, `write_motif` | Four-bar parts, arrays and MIDI · 双声部截取、编码与写回 |
| `preview_quantization`, `quantize_motif` | Preview and apply grid alignment · 预览逐音差异，按选区或声部贴网格 |
| `analyze_tonality`, `confirm_tonality`, `normalize_tonality` | Rank, confirm and restore decisions · 排序、人工确认与旧版标签迁移 |
| `open_library`, `validate_library` | Catalog JSON, directory or ZIP · 曲库读取、分轨与数组校验 |

## Development · 开发与验证

```bash
python -m unittest discover -v
python web/build.py
python web/build.py --check
```

The builder uses the standard library, renders four standalone HTML files, and embeds the shared scale definitions from [scales.json](mbti/scales.json). To exercise the offline pages, install Playwright and Chromium and run `python -m tests.check_web` and `python -m tests.check_editor`. Add `--catalog /path/to/曲目.json` to compare a local catalog with Python. No browser dependencies are required by the package.

网页构建使用 Python 标准库。运行 `python web/build.py` 会同时更新仓库根目录的四份 HTML。浏览器测试需另装 Playwright 和 Chromium，分别运行 `python -m tests.check_web` 和 `python -m tests.check_editor`。

Piano samples · 钢琴采样　[Salamander Grand Piano](https://github.com/Tonejs/audio/tree/master/salamander) by Alexander Holm, [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). The existing offline bank is trimmed, levelled and resampled to mono. 已裁剪、调整音量并转换为单声道。
