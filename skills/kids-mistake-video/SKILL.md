---
name: kids-mistake-video
description: 为小学五年级（大宝）和二年级（二宝）的数学、科学错题制作带中文配音、分步 SVG 动画和大字字幕的 720p MP4 讲解短视频，并完成抽帧视觉验收与钉钉群回传。Use when 家长要求为某道错题、作业题或图片题“出一个讲解视频”“做个微课动画”“拍个讲题视频”时触发。
---

# 小学错题讲解视频制作指南

通过「6 幕结构化脚本 + 自然中文配音（edge-tts）+ 确定性时间轴 HTML/SVG 动画（Playwright）+ ffmpeg 通用封装 + 抽帧视觉验收」，稳定产出约 60–95 秒、2–4 MB、手机钉钉秒播的 720p 高清讲题视频。

可复用合成引擎：`scripts/build_lesson_video.py`（位于本 Skill 目录内，依赖本机 `uvx edge-tts`、Python `playwright`、`ffmpeg`/`ffprobe`）。

## 1. 先拿到准确原题（图文兜底）

- 若消息只给了文字（如「这一题出一个讲解视频」），结合近期对话或错题本 ID（`${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/data/mistakes.json`）定位目标错题；
- 若用户刚在钉钉群发了图文但上下文未透传图片，先按 `kids-mistake-notebook` 的 `dws --profile <DINGTALK_PROFILE> chat +chat-messages --group "<DINGTALK_GROUP_ID>" --download-resources` 拉图，并委派只读 subagent 精准识图与双重验算，**严禁在未 100% 验算答案前开始出片**。

## 2. 6 幕黄金讲题分镜（按孩子年级适配）

固定采用 6 幕节奏，每幕 10–18 秒，总长控制在 65–95 秒：

| 幕次 | 作用 | 视觉设计要点 |
|---|---|---|
| `s1` 读题找关键 | 展示完整原题并逐个高亮关键数字/条件 | 白底大字印刷体 + 温和护眼米白作业纸底色（`#FDFBF7`）；随进度依次点亮数字与关键词 |
| `s2` 避开常见坑 | 揭露孩子最容易掉进去的直觉误区 | 列出典型错解并加删除线，下方独立一行放醒目红框提示（**严禁使用绝对定位斜章压在副标题或文字上**） |
| `s3` 核心动态演示 | **全片灵魂**：把抽象概念变成看得见的动画 | 按题型定制 SVG 动画：锯木头/植树用落刀分段、小数乘法用小数点跳位、多边形面积用割补平移、科学对比实验用控制变量亮灭灯 |
| `s4` 提炼万能口诀 | 一句话把规律钉进脑子 | 暖金高亮口诀卡（大字粗体）+ 紧跟本题数字代入 |
| `s5` 规范列式与验算 | 教标准步骤与自查习惯 | 左侧分步算式 + 综合算式 + 规范答句（带单位）；右侧绿色「倒推验算 ✓」卡片 |
| `s6` 互动小挑战 | 1 道同类变式题趁热打铁 | 前半段显示「动脑筋想一想…」留 3–4 秒思考，后半段弹出答案与鼓励徽章 |

### 分年级适配规范
- **二宝（二年级 · 数学，人教版）**：默认音色 `zh-CN-XiaoyiNeural`、语速 `--rate=-5%`；字号更大、动画更形象（积木/绳子/木头/尺子），字幕简洁短句，称呼「二宝」。
- **大宝（五年级 · 数学/科学，人教版）**：默认音色 `zh-CN-XiaoyiNeural` 或 `zh-CN-XiaoxiaoNeural`、语速 `--rate=0%`；突出图形辅助线、等量关系或控制变量对照表，称呼「大宝」。

## 3. 准备两份输入文件

将本次生成的中间文件放入当前会话 scratch 目录，不要污染业务代码仓：

1. **`scenes.json`**（配音台词 + 底部字幕）：
   ```json
   [
     { "id": "s1", "subtitle": "简洁屏幕字幕（单行不超过 36 字）", "text": "自然口语化的配音朗读文案" },
     { "id": "s2", "subtitle": "...", "text": "..." }
   ]
   ```
2. **`scene.html`**（1280×720 确定性动画页）：
   - 必须包含 `window.TIMELINE = __TIMELINE_JSON__;` 与 `window.renderAt = function(t) { ... };`；
   - 动画全部由传入秒数 `t` 计算进度 `p = clamp((t - sc.start) / sc.duration)` 驱动，**禁止依赖 CSS `transition` / `requestAnimationFrame`**（保证逐帧渲染 100% 确定性、音画精准卡点）；
   - 使用系统无衬线中文字体（`PingFang SC` / `Hiragino Sans GB`），禁止依赖外网 CDN 字体；
   - 顶部保留 68px 标题与 6 幕进度胶囊，底部保留 58px 高对比度字幕条，主体内容严格留在 `top: 68px` 到 `bottom: 88px` 安全区内。

## 4. 一键合成高清 MP4

输出目录固定放到 `${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/exports/`（文件名如 `二宝数学讲解-<主题>-<题号>.mp4`）：

```bash
python3 ~/.agents/skills/kids-mistake-video/scripts/build_lesson_video.py \
  --script-json /path/to/scenes.json \
  --scene-html /path/to/scene.html \
  --out-mp4 "${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/exports/<文件名>.mp4" \
  --work-dir /path/to/work \
  --qa-dir /path/to/qa-frames \
  --voice zh-CN-XiaoyiNeural \
  --rate=-5% \
  --fps 20
```

- 仅修改画面排版重渲染时，追加 `--reuse-audio-dir /path/to/work` 跳过配音合成，大幅提速。
- 脚本返回 JSON，包含 `outMp4`、`sizeBytes`、`durationSec`、`frames` 及 `qaFrames` 抽查帧路径列表。

## 5. 强制视觉抽帧验收与回传

1. **绝不盲发**：将 `qaFrames` 全部 6 张抽查帧路径交给只读 `research` subagent 逐帧看图验收（检查文字重叠、印章/标签遮挡、错别字、算式正确性、字幕截断）；
2. 若任一幕为 `FAIL`，修改 `scene.html` 后带 `--reuse-audio-dir` 重渲染并复检至全部 `PASS`；
3. 验收通过后，在钉钉群回复中简明概括 6 步讲解内容，单独占一行输出 `[SEND_FILE:<MP4绝对路径>]` 直接发送视频，并配合 `dingtalk-group-mention` 艾特家长。
