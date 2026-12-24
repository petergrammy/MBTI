# MBTI-57 · 四小节 MIDI 动机

57 个经过人工复听的四小节样本，保留原调和原编号。**114 个 MIDI 对应 57 个样本**。同一编号的两种版本必须放在同一训练集或测试集里。这里提供符号转录和标签，原始录音留在本地。

| 文件 / Files | 内容 / Contents |
| --- | --- |
| [分轨](分轨/) | 57 个 Tempo、Root、Top 三轨 MIDI · tempo, lower part and lead |
| [仅旋律](仅旋律/) | 同一批样本的 57 个 Top MIDI · lead only |
| [曲目清单.csv](曲目清单.csv) | 曲名、首评、切点、速度、轨道和调式 · track index and review history |
| [曲目.json](曲目.json) | 校订室可读的事件与标签 · events, credits and human labels |
| [编码.npz](编码.npz) | 对齐的音符和力度数组 · piano rolls and velocities |
| [SHA256.json](SHA256.json) | 117 个数据文件的校验值 · file checksums |

## 使用 / Usage

在仓库根目录运行以下代码，或直接在中英文校订室加载本目录的 `曲目.json`。用原编号查找样本，编号不连续。

```python
from mbti import open_library, validate_library

path = "datasets/mbti-57"
print(validate_library(path))
library = open_library(path)
print(library[1].title, library[1].motif.tonality)
```

Each item covers four bars of 4/4 at 12 steps per beat. Notes are `[pitch, start, end, velocity]` with an exclusive end. The grid spans 192 steps. Read the catalog in the editor or use Python from the repository root. Use original IDs to join files. They are not consecutive.

- `roll` has shape `[57, 2, 2, 128, 192]` in sample, Root/Top, onset/hold, pitch and time order. `velocity` has shape `[57, 2, 128, 192]`. Look up rows with `ids`.
- Root 表示可辨认的低音声部。第 17 首保留空 Root，双声部研究可用 `has_root` 选出 56 首。不同音高的叠音保留原稿。Root represents the lower part. Track 17 has an empty Root. Use `has_root` for paired parts and the polyphony flags for monophonic studies.
- `tonality.tonic` 从 C = 0 开始。以 `tonality.modes` 为准，43 首单选、13 首双选、1 首三选。Each tonic is a pitch class with C = 0. Keep all confirmed modes, including multiple compatible labels.
- 38 首首评高于 90 分，另有 19 首首评 90 分，经复核后入选。首评保留修改前的分数。Scores reflect the first listening pass, before edits. These selected examples do not measure the accuracy of the automatic pipeline.
- 数据集未附录音、试听网页、浏览器草稿或模型权重。原曲及其相关权利归相应权利人。No recordings, browser drafts or model weights are included. This collection grants no rights to the underlying songs.
