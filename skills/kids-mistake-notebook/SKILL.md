---
name: kids-mistake-notebook
description: 家庭双娃错题本（五年级大宝 & 二年级二宝）管理、钉钉群随手拍错题归档、过关复测与 A4 打印重做卷 PDF 生成。Use when 家长发送孩子错题（图片或文字）要求记录归档、查询错题或薄弱知识点统计、标记某道错题重做过关/未过关、清空演示题、或要求生成 A4 错题重做卷/同类变式练习卷/家长引导答案 PDF 发回钉钉群。
---

# 家庭双娃错题本操作指南

项目根目录：`${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}`
核心 CLI：`python3 ${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/scripts/mistake_cli.py`
可视化错题本网页：
- 本地离线版：`${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/web/index.html`
- 线上公网版：`https://taobinxian.cloud/cuoti/`
  - 腾讯云静态与资源目录：
    - 网页与数据：`/opt/kids-mistake-notebook/web/`（含 `data.js` 及 `papers/{dabao,erbao}-{child,parent}.pdf` 四份直达 A4 PDF）
    - 纯净重绘配图（SVG）：`/opt/kids-mistake-notebook/assets/diagrams/`（Nginx 映射 `/assets/diagrams/`）
    - 原卷拍照留档：`/opt/kids-mistake-notebook/assets/questions/`（Nginx 映射 `/assets/questions/`）
  - 远程直连家里打印机：腾讯云 `cuoti-print.service`（`/cuoti/api/`，凭据存 `/opt/kids-mistake-notebook/server/.env`）+ 本机 LaunchAgent `com.taobinxian.kids-mistake-printer`（配置存 `~/.config/kids-mistake-printer/worker.env`，连接本机 `HP_Smart_Tank_580_590_series__DA05D0_`），严禁将服务器 IP、SSH 密码、Worker Token 明文写入脚本或对话

## 1. 孩子档案与枚举规范

- `dabao`：**大宝**（小学五年级男娃；重点学科：`数学`、`科学`，均为**人教版教材**）
- `erbao`：**二宝**（小学二年级男娃；重点学科：`数学`，**人教版教材**）
- **精准错因（5 选 1，严禁自造枚举）**：
  - `审题漏看`
  - `计算失误`
  - `概念公式不熟`
  - `思路不会`
  - `步骤不规范`
- **过关状态机**：`pending`（待重做）→ `pass_1`（第 1 次重做过关，+7 天复测）→ `pass_2`（第 2 次复测过关，+14 天复测）→ `mastered`（已消灭）；重做失败则退回 `pending`（+1 天复测）。

## 2. 钉钉群“随手拍/发题”入库 SOP

当家长在群里发来一道错题（文字或图片）时：

1. **提取题目并补全辅导要素**：
   - **图文拉取兜底**：若用户在钉钉群发送了图文消息（如“这题讲解一下 / 记进错题本”）但上下文未附带本地图片路径，立刻用当前群组织拉取最新消息并自动下载图片：
     ```bash
     dws --profile <DINGTALK_PROFILE> chat +chat-messages \
       --group "<DINGTALK_GROUP_ID>" --limit 8 --no-reactions \
       --download-resources --output-dir tmp/dingtalk-q --format json
     ```
     （注意 `--output-dir` 须为工作目录内相对路径；拉图后优先委派只读 subagent 精准识图并返回纯文字结果，避免长编码会话直接读图拖慢延迟。）
   - 确认归属孩子（`dabao` / `erbao`）与学科；若未明说且仅凭题目无法确定年级，先简短确认。
   - **整页拍照筛选铁律（画圈 / 红笔打叉才收录）**：当家长发来包含多道题的整页作业或测试卷照片时，**只将带有「画圈」或「红笔打叉（✗）」标记的题目计入错题本，其他无此类标记的题目一律不计入**；哪怕卷面上的铅笔算式已订正写对，只要该题有画圈或红笔打叉就仍须收录。
   - **原卷拍照与全新重做卷彻底分离（硬性规定）**：
     - 若用户发来的是原题照片（含孩子手写笔迹/红批/订正），将原卷图或局部裁剪图存到 `assets/questions/` 写入 `image` 字段；
     - `image` **仅作家长查看的原卷留档**（只出现在家长引导答案卷末尾及网页错题详情弹窗的「原卷拍照留档」区块），**严禁放入学生重做卷（PDF 与网页预览均不得出现旧作业本截图）**，确保学生拿到的是解析后重新排版的全新干净试卷。
   - **原题与变式新题均必配纯净重绘矢量图（硬性规定）**：
     - 凡原题或同类变式新题涉及几何图形、平面/立体组合图、线段图、数轴、钟表或科学实验示意图，**原题与每一道变式新题都必须各自重绘一张纯净 SVG 矢量图**，存至 `assets/diagrams/`（建议命名 `<错题ID>.svg` 与 `<错题ID>-v1.svg`），分别写入 `diagram` 与 `variants[].diagram`；禁止新出的变式题缺图或只用文字硬描；
     - 有了清晰配图后，题干保持自然简洁的试卷表述，去掉多余的括号图形文字描述；
     - **防泄题**：图上只画题干明确给出的条件、尺寸、角度和直角/平行标记，**严禁画出解题所需的分割辅助线、延长线、答案数值或手写痕迹**；
     - **防破图与防裁剪**：SVG 内 `style` 属性的字体名一律用单引号（严禁在双引号属性内嵌套未转义双引号导致 XML 解析失败 `naturalWidth=0`），`viewBox` 四周留足边距（尤其左缘/顶缘标注数字时），生成后必须用 `xml.etree.ElementTree.parse()` 逐个校验通过；
     - **左写右图与紧凑配图比例**：学生重做卷与网页打印版一律采用**「左栏题干 + 宽敞开放式手写答题框、右栏放图形（约 38% 宽）」**的双栏排版，严禁把图压在题干和答题区中间占用书写空间；遇到多选项横向宽图（如 A/B/C/D 四选一图）时，优先重排为 **2×2 网格**或紧缩空白间距的紧凑比例（宽高比尽量控制在 2:1 以内），确保放在右侧栏时数字与线条依旧清晰好读。
   - 结合对应年级生成结构化字段：
     - `unit`（教材单元）与 `knowledgePoints`（1～3 个具体知识点）
     - `errorType`（严格从上述 5 选 1）
     - `correctAnswer` 与简明 `analysis`
     - `parentGuide`（**2～3 步启发式家长引导话术**，帮助家长一步步提问，不直接甩答案）
     - `variants`（至少 1～2 道换数字/换场景的同类变式题，带图题必须同时配好 `variants[].diagram`；二年级优先用男娃感兴趣的乐高、足球、恐龙等生活场景）
2. **执行入库与全量同步**：
   - 将单条错题 JSON 写入临时文件（如 `/tmp/new_mistake.json`），运行：
     ```bash
     python3 ${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/scripts/mistake_cli.py add \
       --json-file /tmp/new_mistake.json --format json
     ```
   - `add` 会自动分配题号（如 `DB-20261204-001` / `EB-20261204-001`）并同步刷新 `web/data.js`；
   - 同步上线时，将最新 `web/data.js`、新增/更新的 `assets/diagrams/*.svg`、`assets/questions/*` 以及重生成的 `web/papers/{dabao,erbao}-{child,parent}.pdf` 一并上传至腾讯云对应目录（确保权限 `644`），刷新 `https://taobinxian.cloud/cuoti/` 即可生效。
   - 若库中仍有演示题，可用 `clear-demo` 清空示例题，仅保留真实错题。
3. **群内回复要点**：
   - 报出已入库的题号、孩子/科目、精准错因与知识点；
   - 直接亮出 **2～3 步家长引导话术**（方便女主人当场讲题用）；
   - 顺手附上 1 道刚配好的同类变式题；
   - 回复末尾附上错题本直达地址（如联动了积分乐园一并附上），并配合 `dingtalk-group-mention` 在末尾单独一行加 `[AT_USER:<PARENT_USER_ID>:<家长昵称>]`。

### 批量多页作业精批、防漏检与裁图规范

1. **防漏检（疑点必标）**：逐页识图时，只要同页发现以下任一异常，**严禁直接判成“全对”**，必须在群内回复中单列「待家长核对疑点」，说明图面依据与算术差异，由家长确认后再决定是否补录：
   - 同页其余题都有老师红笔 `✓`，唯独某题**没有任何红笔批改**；
   - 题旁出现**蓝笔/黑笔单独圈记或明显涂改痕**；
   - 括号或横线内的填数与题旁补记算式/得数**前后矛盾**。
2. **多页并发提速**：3 页以上的批量作业照片，按**每页 1 个只读 subagent**（或每组不超过 2 页）并发识别，并在 prompt 中明确单页输出精简 JSON/清单、避免反复重看同一张图，控制整体耗时。
3. **原卷裁图验收**：生成 `assets/questions/` 局部裁图后，委派只读 subagent 快速核对四边是否切齐（完整保留题干、图形、原解与订正，不切掉文字、不带入邻题半行），发现裁偏立刻微调边界再同步线上。

## 3. 生成 A4 重做卷与家长答案 PDF（并发回群里）

周末复习或考前冲刺时执行：

```bash
python3 ${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/scripts/mistake_cli.py export-paper \
  --student <dabao|erbao> \
  [--subject <学科>] \
  [--status active|pending|all] \
  [--ids <id1,id2>] \
  [--include-originals | --no-originals] \
  [--include-variants | --no-variants] \
  [--title "<自定义试卷标题>"] \
  --format json
```

- 从返回 JSON 中读取 `childPdf`（孩子无答案重做卷）和 `parentPdf`（家长引导与答案页）的绝对路径。
- **出卷必做视觉验收**：凡本次出卷包含新绘或修改过的 SVG 配图，发回群里前必须先用无头浏览器打开导出的重做卷 HTML 校验全部 `<img>` 加载成功（`naturalWidth > 0`），并将实际导出的 A4 PDF 渲染为逐页图片委派独立只读 subagent 核查：确认 **图形全部位于题目右侧栏不占用左侧书写空间、左侧开放式手写答题区宽敞够用、0 破图、0 数字/标签被边界裁剪或重叠、0 泄题辅助线、0 原卷拍照混入学生卷、无跨页截断**，发现瑕疵立即修复重导再发。
- 在钉钉群回复中，分别单独占一行输出 `[SEND_FILE:<studentPdf绝对路径>]` 和 `[SEND_FILE:<parentPdf绝对路径>]` 直接发送给家长打印，同时把最新 PDF 覆盖上传到腾讯云 `/opt/kids-mistake-notebook/web/papers/{dabao,erbao}-{child,parent}.pdf`，确保网页端远程打印与群内附件完全一致。

## 4. 其他常用命令与拍照自动联动

- **网页/打印机/积分一键联动（推荐优先使用）**：当收到家长拍回的已做重做卷照片、或需要把打卡/遥控打印/积分直接同步到线上网页时，配合 `family-study-autopilot` 技能调用 `scripts/family_autopilot.py`（支持 `status`、`sync-progress`、`batch-review`、`undo-review`、`print-mistakes --student <dabao|erbao> --mode <both|originals|variants>`、`award-points`）；**在运行 `add` / `build-web` 前先跑 `sync-progress`**，避免本地与网页端打卡记录漂移。
- **离线重做过关/失败打卡（仅改本地）**：
  ```bash
  python3 ${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/scripts/mistake_cli.py review \
    --id <错题ID> --result <pass|fail> [--note "备注"] --format json
  ```
- **查看错题统计与薄弱知识点**：
  ```bash
  python3 ${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/scripts/mistake_cli.py stats \
    [--student <dabao|erbao>] --format json
  ```
- **查询/筛选错题清单**：
  ```bash
  python3 ${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/scripts/mistake_cli.py list \
    [--student <dabao|erbao>] [--subject <学科>] [--status active|pending|pass_1|pass_2|mastered] --format json
  ```
- **一键清空内置演示题**（仅删除 `isDemo: true`，保留所有真实错题）：
  ```bash
  python3 ${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/scripts/mistake_cli.py clear-demo --format json
  ```
- **手动重建网页数据**：
  ```bash
  python3 ${KIDS_MISTAKE_HOME:-~/kids-mistake-notebook}/scripts/mistake_cli.py build-web --format json
  ```

## 5. 口算专项出卷与拍照批改偏好（家庭固定习惯）

- **100 题口算版式默认 2 页 A4**：每页约 48～52 题、4 列宽排、大字号（14.5–15px）配充足手写空位，兼顾二年级书写空间与拍照批改识别率（除非明确要求单页压缩）。
- **省纸打印原则**：发往家里打印机 `HP_Smart_Tank_580_590_series__DA05D0_` 时默认只打印孩子练习卷，家长核对答案页单独生成 1 页 PDF 发到钉钉群方便手机核对，不浪费纸张打印答案。
- **拍照批改闭环**：收到家长拍回的已做卷子照片时，委派读图核对（或逐题复核），报出总分/错题清单（题号、孩子答案、正确答案）与错因归类，并按需直接将错题自动入库到对应孩子的错题本及同步线上页面。
