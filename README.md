# MBTI

MIDI-Based Tokenization Initiative · 0.5.0

[English guide](docs/guide.en.md) · [中文指南](docs/guide.zh-CN.md) · [Python API](#python-api)

**Experimental in 0.5.0 · [OpenAI review](docs/guide.en.md#experimental-openai-review).** Inspect the [prompt and decision schema](mbti/review/prompts/) or preview the request locally. Explicit submission sends candidate note events and timing features. The original audio stays on your device. The quality of live model decisions has not been evaluated.

**0.5.0 实验功能 · [OpenAI 候选复核](docs/guide.zh-CN.md#openai-候选复核实验功能)。** [提示词与决策格式](mbti/review/prompts/)随包提供。可在本机预览，明确提交后才会发送候选音符和选段特征。原音留在本机。真实模型的校订效果尚未验证。

## [MBTI-57 · MIDI dataset / MIDI 数据集](datasets/mbti-57/)

57 reviewed four-bar motifs with human tonic and mode labels. Each has a [Root + Top MIDI](datasets/mbti-57/分轨/) and a [Top-only MIDI](datasets/mbti-57/仅旋律/). Open [the catalog](datasets/mbti-57/曲目.json) in either editor or load it with `open_library("datasets/mbti-57")`.

57 首人工复听的四小节动机，含主音和调式标签。可浏览[曲目清单](datasets/mbti-57/曲目清单.csv)，或[下载仓库 ZIP](https://github.com/petergrammy/MBTI/archive/refs/heads/main.zip) 后在校订室导入 `datasets/mbti-57/曲目.json`。数据集随仓库提供，未打入 Python 安装包，未附原始录音。

## Offline tools · 离线工具

| Language / 语言 | Analyze, edit and encode / 分析、校订与编码 | Edit directly / 直接校订 |
| --- | --- | --- |
| English | [MIDI to C](./midi-to-c.en.html) | [MIDI editor](./midi-editor.en.html) |
| 简体中文 | [MIDI 归一到 C](./midi-to-c.zh-CN.html) | [MIDI 校订室](./midi-editor.zh-CN.html) |

Open one downloaded HTML file for offline MIDI work. Audio inference requires the optional local service below. In MIDI to C, click **MIDI editor** to edit the selected phrase. **Apply & return** sends the current score back to the converter. Export a JSON backup to keep a whole editing session.

下载其中一个 HTML 文件，用浏览器打开即可离线处理 MIDI。音频推理需启动下方的可选本机服务。主页点击**MIDI 校订室**进入当前选段，**应用并返回**将当前曲目的校订稿带回主页。多首进度请在校订室里备份为 JSON。原曲、曲库与草稿均留在本机。

| Export mode / 导出方式 | Result / 输出 |
| --- | --- |
| `sparse` | JSON piano roll with 128 fixed pitch rows and optional onset/hold channels. 固定 128 个音高行，可选起音、延音双通道。 |
| `time` | Python note intervals and a two-channel `motif` ordered from highest to lowest pitch. 从高音到低音排列的独立音符区间，以及起音、延音双通道 `motif`。 |

In `time` mode, the two-bar example produces a `2 × 25 × 96` motif at 12 steps per quarter note.

在 `time` 模式下，内置的两小节示例按每个四分音符 12 格导出，形状为 `2 × 25 × 96`。

## Audio to MIDI · 音频转 MIDI

From the repository, install the optional dependencies and verified weights once. Then run the last command whenever you need the local app. Use `--lang zh-CN` for Chinese.

在仓库根目录运行。前两行只需执行一次。已有冻结模型时可省略第二行，在最后一行添加 `--model-dir 模型目录`。中文页将 `en` 改为 `zh-CN`。

```bash
python -m pip install ".[audio]"
python -m mbti.audio models
python -m mbti.audio serve --lang en --open
```

The service listens on 127.0.0.1. It accepts one recording at a time. There is no external inference API. Review the estimates before using them as labels. See [audio setup and API](docs/guide.en.md#local-audio-transcription).

录音交给 127.0.0.1 上的本机服务，一次处理一个文件，不调用外部推理 API。自动提取结果未经人工确认。详见[音频配置与接口](docs/guide.zh-CN.md#本机音频转录)。

## Experimental review · 实验性复核

With the local audio models installed, preview the exact request from the repository root. These commands do not submit a recording or call the model.

备好本机音频模型后，在仓库根目录安装可选依赖，预览完整请求。下面的命令不会向 OpenAI 发出请求。

```bash
python -m pip install ".[audio,review]"
python -m mbti.review recording.mp3
```

The webpages and `mbti.audio` continue to run locally. See the guides for explicit submission, API costs, response checks and draft exports.

网页和 `mbti.audio` 仍在本机运行。仅在 Python 或命令行中显式启用复核才会调用模型，具体步骤及费用提示见指南。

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

内置示例只有两小节，可用于调式分析。四小节功能可导入 MBTI-57 或自己的文件。算法排名仅供参考，指定主音后会预选所有无外音的调式，允许改选或只确认主音。

| API | Use · 用途 |
| --- | --- |
| `audio.find_segments`, `audio.transcribe_segment`, `audio.audio_to_midi` | Local recording to candidates, events and MIDI · 录音选段、转录与 MIDI 写回 |
| `review.prepare_review`, `review.review_audio` | Experimental local preview and optional OpenAI review · 实验性本机预览及可选的 OpenAI 复核 |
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

The builder uses the standard library, renders four standalone HTML files, and embeds the shared scale definitions from [scales.json](mbti/scales.json). To exercise the offline pages, install Playwright and Chromium and run `python -m tests.check_web`, `python -m tests.check_editor` and `python -m tests.check_audio_web`. Add `--catalog /path/to/曲目.json` to either of the first two commands to compare a local catalog with Python. No browser dependencies are required by the package.

网页构建使用 Python 标准库。运行 `python web/build.py` 会同时更新仓库根目录的四份 HTML。浏览器测试需另装 Playwright 和 Chromium，分别运行 `python -m tests.check_web`、`python -m tests.check_editor` 和 `python -m tests.check_audio_web`。最后一项默认使用测试替身验证交互，加 `--recording 本地录音 --model-dir 模型目录` 才会运行真实模型。

Piano samples · 钢琴采样　[Salamander Grand Piano](https://github.com/Tonejs/audio/tree/master/salamander) by Alexander Holm, [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). The existing offline bank is trimmed, levelled and resampled to mono. 已裁剪、调整音量并转换为单声道。
