# kids-learning-skills

家庭小学错题本管理、A4 打印重做卷生成与分步 SVG 动画讲解短视频 Agent Skill 合集（已脱敏通用模板版）。

## 包含技能

| Skill | 定位 |
| :--- | :--- |
| `kids-mistake-notebook` | 小学错题随手拍归档、薄弱知识点统计、过关复测与 A4 打印重做卷 PDF 生成 |
| `kids-mistake-video` | 小学数学/科学错题分步 SVG 动画 + 中文配音 + 字幕 720p MP4 微课短视频生成 |

## 配置说明

使用前请将本地工作目录配置为环境变量 `KIDS_MISTAKE_HOME`（默认 `~/kids-mistake-notebook`），如需接入群聊回传请自行替换 `<DINGTALK_PROFILE>`、`<DINGTALK_GROUP_ID>` 与 `<PARENT_USER_ID>`。

## 安装

```bash
chmod +x install.sh && ./install.sh
```
