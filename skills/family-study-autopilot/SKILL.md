---
name: family-study-autopilot
description: 家庭学习拍照与一句话自动联动总控技能（打通双娃错题本网页、家里打印机、听背小助手与家庭积分乐园）。Use when 家长在钉钉群发来「写完的错题重做卷/举一反三卷照片」「学校作业/测试卷错题照」「听写纸/口算卷照片」，或说一句「某题过关了/没过关」「帮大宝/二宝打印某几道原题或举一反三」「随机抽几道题打印」「给孩子加积分」「查一下错题进度和积分」要求免开网页自动联动操作时触发。
---

# 家庭学习拍照联动操作指南 (`family-study-autopilot`)

核心目标：家长在群里发一张照或说一句话，直接通过后端 API 自动联动 **错题本网页 (`<CUOTI_BASE_URL>`)**、**家里打印机**、**听背小助手 (`<TINGBEI_BASE_URL>`)** 与 **家庭积分乐园 (`<JIFEN_BASE_URL>`)**，并保持云端打卡与本地 `mistakes.json` 双向一致，免去手机点页面的操作成本。

- 项目根目录：`${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}`
- 统一联动脚本：`${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/scripts/family_autopilot.py`（或本技能附带的 `scripts/family_autopilot.py`）
- 本机加密配置文件：`~/.config/family-study-autopilot/autopilot.env`（`600` 权限，包含 `CUOTI_API_BASE`、`TINGBEI_API_BASE`、`JIFEN_API_BASE`、`FAMILY_PIN`、`JIFEN_MEMBER_DABAO`、`JIFEN_MEMBER_ERBAO`、`DATA_DIR`；严禁在对话或代码里输出明文口令/Token/IP）
- 孩子代号：`dabao`（大宝）、`erbao`（二宝）；对外回复与文档一律使用昵称。

## 1. 四大高频联动场景 SOP

### 场景 A：家长拍「写完的错题重做卷 / 举一反三卷」发群里
1. **拉图与只读识图**：
   - 若上下文无本地图路径，先按 `kids-mistake-notebook` 用 `dws --profile <DINGTALK_PROFILE> chat +chat-messages --group "<DINGTALK_GROUP_ID>" ... --download-resources` 拉图。
   - 委派只读 subagent 识别照片里每道题印着的唯一题号（如 `DB-20261205-001`、`对应原题 EB-20261205-002 · 变式 1`）、孩子手写过程和最终答案，对照本地 `data/mistakes.json` 的标准答案逐题判对错（`pass` / `fail`）。
2. **自动联动网页过关打卡 + 本地同步 + 消灭加分**：
   ```bash
   python3 ${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/scripts/family_autopilot.py batch-review \
     --item DB-20261205-001:pass:重做独立算对 \
     --item DB-20261205-002:fail:底和高看反 \
     --format json
   ```
   - 自动先做云端同步再写入云端 `/cuoti/api/reviews` 并同步回本地 `mistakes.json` 与 `web/data.js`；
   - 网页刷新立刻点亮对应星星、涨 XP、解锁勋章；任意题首次三关全过（`mastered`）时，服务端自动给家庭积分乐园 **+2 分**。
   - 若发现某题误判，立刻用 `undo-review --review-id <id>`（或 `--id <错题ID>`）精准撤回。
3. **群内闭环回复**：
   - 报出每题批改结果、状态推进（如 `待重做 → 第1关通过`，下次复测日期）、经验段位与自动加分情况；
   - 没过关的题给出 2 步家长启发讲题话术，并主动询问是否只把没过的题发家里打印机重练（如家长消息里已明说“没过的直接打印”，则按场景 D 单娃直打）。

### 场景 B：家长拍「学校作业 / 卷子」录新错题并联动网页与打印
1. **先同步防漂移**：入库新错题前先执行 `family_autopilot.py sync-progress`，确保本地 `mistakes.json` 包含网页上最新的过关记录。
2. **按 `kids-mistake-notebook` 标准入库**：严格遵守画圈/红叉才收录、原卷留档与纯净 SVG 矢量图彻底分离、原题和每道变式均配纯净 SVG，并同步最新 `web/data.js`、`assets/` 与 `web/papers/` 至云端静态目录。
3. **按需自动发家里打印机**：如家长顺带要求“把这几道原题/举一反三打印出来”，直接执行 `family_autopilot.py print-mistakes --student <dabao|erbao> --ids <新题号> --mode <originals|variants|both> --wait`。

### 场景 C：家长拍「听写纸 / 口算卷 / 学习表现」联动积分
1. 委派只读 subagent 逐字/逐题批改，报出得分、错字/错题明细。
2. 错题按需入库错题本；全对、明显进步或家长要求表扬奖励时，调用直连积分接口：
   ```bash
   python3 ${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/scripts/family_autopilot.py award-points \
     --student erbao --points 2 --tag "听写全对" \
     --description "二宝第六单元听写全对" \
     --event-id "dictation-erbao-20261207-u6" --format json
   ```
   - 传稳定 `--event-id` 保证幂等，重试绝不重复加分。

### 场景 D：一句话免开网页遥控（查战绩 / 报过关 / 单娃打印 / 加积分）
- **查两娃实时战绩、打印机在线态与积分余额**：
  ```bash
  python3 ${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/scripts/family_autopilot.py status --format json
  ```
- **单娃遥控打印（严格禁止一次混打两娃）**：
  ```bash
  # 示例：给大宝随机抽 2 道待消灭题，只打举一反三（先 --dry-run 核对或直接 --wait 等出纸）
  python3 ${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/scripts/family_autopilot.py print-mistakes \
    --student dabao --random 2 --mode variants --edition child --wait --format json

  # 示例：只打指定原题
  python3 ${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/scripts/family_autopilot.py print-mistakes \
    --student erbao --ids EB-20261205-001,EB-20261205-002 --mode originals --wait --format json
  ```
- **仅同步网页手动打卡到本地**：
  ```bash
  python3 ${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/scripts/family_autopilot.py sync-progress --format json
  ```

## 2. 防误操作护栏（铁律）

1. **单娃隔离打印**：`print-mistakes` 强制指定 `--student dabao` 或 `--student erbao`；除非家长明确要求打印两个娃，严禁连续自动发两份整本卷。
2. **默认省纸**：遥控打印默认 `--edition child`（只打孩子重做卷），家长解析需要时单独发群或显式 `--edition parent`。
3. **先同步再入库**：凡修改本地 `mistakes.json` 或重建 `web/data.js` 前，务必先跑一次 `sync-progress`，避免覆盖家长在网页上刚点的过关记录。
4. **隐私与群回复规范（艾特必带产品地址）**：回复中不输出服务器 IP、口令、Token 或孩子真实姓名；群内回复按需在末尾单独一行用 `[AT_USER:<PARENT_USER_ID>:<家长昵称>]` 触发蓝字提醒，且**每次艾特都必须直接附上本次涉及产品的直达链接**（`<CUOTI_BASE_URL>`、`<TINGBEI_BASE_URL>`、`<JIFEN_BASE_URL>`），方便手机直接点开查看。
