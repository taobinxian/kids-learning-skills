# kids-learning-skills

家庭小学错题本管理、A4 打印重做卷生成、分步 SVG 动画讲解短视频与拍照自动联动 Agent Skill 合集（已脱敏通用模板版）。

## 包含技能

| Skill | 定位 |
| :--- | :--- |
| `family-study-autopilot` | 家庭学习拍照与一句话自动联动总控技能（打通错题本网页打卡、单娃遥控打印、听背小助手与家庭积分乐园，附 `scripts/family_autopilot.py`） |
| `kids-mistake-notebook` | 小学错题随手拍归档、薄弱知识点统计、过关复测与 A4 打印重做卷（原题/举一反三三模式）PDF 生成 |
| `kids-mistake-video` | 小学数学/科学错题分步 SVG 动画 + 中文配音 + 字幕 720p MP4 微课短视频生成 |

## 配置说明

1. 使用前请将本地错题本工作目录配置为环境变量 `KIDS_MISTAKE_HOME`（默认 `~/kids-mistake-notebook`），如需接入群聊回传请自行替换 `<DINGTALK_PROFILE>`、`<DINGTALK_GROUP_ID>`、`<PARENT_USER_ID>` 与 `<CUOTI_BASE_URL>` / `<TINGBEI_BASE_URL>` / `<JIFEN_BASE_URL>`。
2. 如启用 `family-study-autopilot` 自动化联动，请在本机创建 `~/.config/family-study-autopilot/autopilot.env`（`chmod 600`），配置 `CUOTI_API_BASE`、`TINGBEI_API_BASE`、`JIFEN_API_BASE`、`FAMILY_PIN`、`JIFEN_MEMBER_DABAO`、`JIFEN_MEMBER_ERBAO` 与 `DATA_DIR`。

## 安装

```bash
chmod +x install.sh && ./install.sh
```
