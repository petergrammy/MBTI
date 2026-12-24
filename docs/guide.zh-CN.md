# MBTI 0.5.0 使用指南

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

## MIDI 校订室

[独立校订室](../midi-editor.zh-CN.html)直接打开本地 MIDI、曲库 JSON、动机 JSON 或校订备份。也可以从[主页](../midi-to-c.zh-CN.html)选择声部和起始小节后进入。点击「应用并返回」把当前曲目的原调事件交回主页。只选部分声部时，原曲库条目保留，另添一条选段。点击「返回」可暂时收起校订室。

- **范围。** 每段为匀速 4/4 拍四小节，共 192 格。长文件可指定起始小节，短文件末尾留空，跨边界音符只保留选段内的时值。导入时按每拍 12 格取整。支持 MIDI 音高 0–127，忽略第 10 通道。导出保存起止、音高、力度、拍号及速度，无法还原原文件中的踏板、弯音、音色或其他轨道。
- **试听。** 选「载入原曲」，填入这四小节在录音里的起点秒数。已裁好的片段可填 0。按空格播放，按 1、2、3 切换原曲、MIDI、叠听。拖选波形设循环范围。支持 1×、0.75× 和 0.5×。录音应与 MIDI 同速，页面不会自动跟踪自由速度。
- **改谱。** T 和 R 切换 Top、Root。点空白处或拖画新增，拖中部移动，拖边缘改时值。Shift 多选或框选，方向键微调，Alt / Option 可逐格移动。选中后可输入音高、起格、时值与力度。改动已确认范围内的音符会让调式待复核。撤销会恢复之前的状态。
- **筛选与保存。** 可按原始评分、曲名、完成状态筛选。「只看 90 分」精确匹配 90 分。草稿按来源、切点和底稿保存。浏览器可能限制本地存储，关闭网页前用 Ctrl / ⌘ + S 备份。旧版 `motif-editor/1` 可单独恢复，也能在已有曲库中按编号、摘要、速度和切点匹配。单独打开缺少底稿的旧备份时，以备份中的音符为还原起点。
- **导出。** 可下载分轨、仅 Top、动机 JSON 或批量 ZIP。校订室的动机 JSON 保存原调事件与整段调式，可用 `open_library` 读取。需要数组时回到主页导出或调用 `encode_motif`。校订备份保留局部调式、笔记、进度和原声起点。录音需另行载入。

## 贴网格

「吸附」设置手动编辑步长。「贴网格」批量调整已有音符。可选已选音符、当前轨或两轨，预览原起止、变更后起止和最大偏移。应用后可一步撤销。1、3、4、6、12 格分别为基础格、十六分音符、八分三连音、八分音符和四分音符。

```python
from mbti import open_library, preview_quantization, quantize_motif

library = open_library("motif.json")
motif = next(iter(library.values())).motif
plan = preview_quantization(motif, unit=3, edges="both", selection="top")
if plan.blocked is None:
    for change in plan.changes:
        print(change.layer, change.index, change.before, change.after)
    aligned = plan.apply()
else:
    print(plan.blocked.layer, plan.blocked.index, plan.blocked.note)

same_length = quantize_motif(motif, unit=3, edges="start", selection={"top": [0]})
```

`selection=None` 处理双轨，也可传 `"top"`、`"root"` 或按原始轨内下标从 0 开始选音。算法用动态规划，在每个边界前后一个网格单位内最小化起止位移的平方和。未选音符固定，同轨同音高不重叠。`both` 同时对齐起止，原为单声部的轨道保持单声部。`start` 只贴起点并保持时值，不同音高可能产生重叠，见 `plan.overlap`。无法安放时整批不应用，调用 `apply()` 或直接量化会抛出 `QuantizationConflict`。返回新动机，保留音符数量、音高和力度。

## 本机音频转录

下载 HTML 即可编辑已有 MIDI。音频转录额外用到 Beat This!、HDemucs 和 Basic Pitch，由本机 Python 执行。权重约 327 MiB，仓库、网页和 Python 安装包均不内嵌这些权重。

### 启动与试听

在仓库根目录执行以下命令。普通 MIDI 安装不需要这些依赖。

```bash
python -m pip install ".[audio]"
python -m mbti.audio models
python -m mbti.audio check
python -m mbti.audio serve --lang zh-CN --open
```

- 首次安装会联网获取依赖和权重。已保存权重时，省略 `models`，通过环境变量 `MBTI_MODEL_DIR` 或子命令的 `--model-dir` 指定包含 `small0.ckpt`、`hdemucs_high_trained.pt` 和 `basic_pitch/saved_models/icassp_2022/nmp.onnx` 的目录。默认目录为 `~/.cache/mbti/models`。程序按[冻结清单](../mbti/audio/_weights.py)校验文件，拒绝不匹配的权重。推理过程不联网。
- 中英文主页和独立校订室均有「音频转 MIDI」入口。直接打开 HTML 时，按提示转到本机版。服务默认只监听 `127.0.0.1:18765`。端口被占用时会自动另选空闲端口，请打开终端显示的地址，或用 `--open` 自动打开。浏览器只向同源本机服务发送所选文件，临时录音在请求结束后清理。按 Ctrl+C 关闭服务。
- 选择单声道或立体声 MP3、WAV、FLAC。浏览器入口限 128 MiB、8–96 kHz、最长 20 分钟且不超过 5760 万采样帧。每次处理一首。固定选段最长 30 秒。更长文件可直接使用 Python API，内存用量随音频长度增长。
- 选择「自动选段」并点击「提取动机」。点击候选可听原录音、换段或微调起点和速度。选择「指定四小节」可用播放位置设起点，填速度自动算终点，也可改终点反算速度。候选分数表达排序依据，不代表正确率。
- 「同步校订」把原曲、时间窗、Top 和 Root 一起交给钢琴卷帘窗。原始自动稿可另存为 JSON，保留候选、检测分支、低音来源和录音摘要。下载 MIDI 时可选分轨或仅旋律。已校订的草稿和人工调式需另外保存。找不到可靠起音时保留空 Top，禁止直接导出该候选的 MIDI，可换段或进入校订室手工补录。

### Python 接口

```python
from mbti import audio

engine = audio.AudioEngine()  # 也可传 model_dir
candidates = engine.find_segments("recording.mp3", limit=5)
result = engine.transcribe_segment("recording.mp3")
print(result.segment, result.detector, result.root_source)
if result.motif is not None:
    result.write_midi("parts.mid")
    result.write_midi("top.mid", top_only=True)
```

`find_segments` 返回第一轮候选。省略时间窗的 `transcribe_segment` 会复评前两个候选，因此胜出片段可能变化。要固定某段，可传 `engine.transcribe_segment(path, candidates[0])`，或传 `start=起点秒数` 和 `end=终点秒数`、`bpm=速度` 中的一项。固定窗口可显式传入已有的 `reference_root` 复现旧版对照，结果标为 `reference`。默认重新推断 Root。使用 `audio.audio_to_midi(path, output)` 可一步写回，未识别到 Top 时抛出异常。使用 `result.as_dict(title=...)` 查看空轨与证据。扫描找不到可用选段时，候选列表为空，全自动转录抛出 `NoSegmentError`。

命令行可用 `python -m mbti.audio transcribe recording.mp3 parts.mid --json candidate.json`。输出须为新文件。结果按每拍 12 格、四小节 192 格编码，MIDI 每拍 480 tick，保留原调、力度与来源时间标记。空 Top 的 JSON 可在校订室打开。构造有效 `Motif` 需要非空 Top。

### 冻结算法的复现范围

1. 对原始声道均值跟踪节拍和强拍。按每秒 25 帧提取 128 个音高的中心与侧向频谱。比较低、中、高频变化，按重复程度、强拍支持、拟合误差和能量给候选排序。
2. 对前两个候选分别加 0.65 秒上下文。HDemucs 分离声部，Basic Pitch 提供音高和起音证据。原版复评函数使用初步伴奏音符的显著性、覆盖、声部清晰度等排序。从胜出片段的贝斯声部取 Root，证据不足时检查伴奏的真实低声部。选段之间不拼接音符。
3. 在同一片段上运行冻结的单线 Top 提取。联合左右声道、均值、半差与分离伴奏的起音及泛音强度。按片段内谱峰强度的第 20 与第 90 百分位之比，低于 0.20 用短起音分支，其余用延音跟踪。音高覆盖 MIDI 0–127。空输出保持为空。
4. 旧对照固定了切点，部分沿用旧 Root。完整自动流程会重新选段，不含逐曲例外、人工稿和确认标签。多声部重叠、强混响、弱起音和自由速度仍需重点复听。

`AudioEngine` 默认在进程内最多缓存 8 条候选列表和转录结果，按录音内容、窗口与参考低音区分。分离波形不写入缓存。传 `cache_size=0` 可禁用，`clear_cache()` 释放缓存及模型。复测使用 Python 3.12、NumPy 1.26.4、SciPy 1.13.1、PyTorch 和 torchaudio 2.9.1、ONNX Runtime 1.24.4、Beat This! 1.1.0、SoundFile 0.14.0、soxr 1.2.0。不同硬件和依赖版本可能有浮点差异。

## OpenAI 候选复核（实验功能）

这一功能用于比较本机转录初稿与模型建议。模型只根据符号化证据判断，不能听见录音。接口和文件回读已通过模拟测试，校订质量及节省的人工工时尚未验证。网页和默认音频接口均不触发云端请求。

### 先在本机查看请求

完成上面的音频模型准备后，在仓库根目录运行。前两条预览命令分别比较自动候选和锁定一个四小节窗口，都不需要 API 密钥。

```bash
python -m pip install ".[audio,review]"
python -m mbti.review recording.mp3
python -m mbti.review recording.mp3 --start 12 --bpm 120
```

自动模式保留本机首选 A，若有第二候选，再单独转录 B。用 `--start` 搭配 `--bpm` 或 `--end` 可以锁定片段。起止时间以秒为单位。预览输出是可直接检查的请求参数。它包含[提示词](../mbti/review/prompts/review.md)、[决策格式](../mbti/review/prompts/decision.json)、候选排序、节拍特征、检测方式及音符事件。它不含录音、分离音轨、曲名、路径、录音摘要、人工评分或调式标签。音符事件依然包含旋律信息，请只提交允许交给外部服务处理的材料。

### 需要时提交一次

按 [OpenAI 官方指南](https://developers.openai.com/api/docs/quickstart)在本机设置 `OPENAI_API_KEY`，切勿写进网页或提交到仓库。以下命令会调用一次 [Responses API](https://developers.openai.com/api/docs/guides/structured-outputs)，可能产生 API 费用。默认模型为 `gpt-5-mini`，可用 `--model` 选择支持严格结构化输出的模型。默认客户端设置 `store=False` 并关闭自动重试。

```bash
python -m mbti.review recording.mp3 --send --out comparison
```

通过 Python 可先预览再明确提交。同一个计划可复用本机计算结果。请使用未占用的输出目录。

```python
from mbti.review import prepare_review

plan = prepare_review("recording.mp3")
print(plan.request())
# 确认本次数据和费用后，再执行下面两行
# result = plan.submit()
# result.save("comparison")
```

也可以用 `from mbti.review import review_audio` 后调用 `review_audio("recording.mp3")` 一次完成本机转录和在线复核。传入自定义 `client` 时，连接地址、重试等由该客户端控制。

### 解读与复听

- 每个编号对应同一窗口的一条完整观测。T 是初稿主旋律，R 是低声部，U 是伴奏中额外检测到的音符。模型选择一个窗口，保留、编辑或弃权。只可删除该窗口内的 T/R，或将该窗口的 U 选入 Top。
- 本机检查编号、轨道、边界、力度和同音重叠。未知编号、跨段拼接、无效操作及不完整响应都会报错。模型无法直接写音高或时值，两个检测器都漏掉的音符需要人工复听。
- `baseline.json` 保存冻结初稿。`review.json` 记录候选、提示词版本和决策。`draft.json` 保存待复听稿。非空稿件附同名 MIDI。弃权时只保存初稿和复核记录。输出目录已存在时会拒绝写入。
- 将两份 JSON 分别载入 MIDI 校订室，配上本机原曲，核对切点和音符。可先锁定同一个片段比较逐音质量，再用自动模式评估选段。所有建议保留待复核状态。
