# market-brief

每天早晚自动抓取**全球财经快讯 + 币圈行情**，去重、按 A 股板块打标打分，再用大模型写成“能在一分钟读完”的推送，通过 Server酱 发到微信。

> 个人研究项目，仅供学习交流，不构成任何投资建议。

## 特点

- **板块全覆盖**：31 个 A 股板块词表 + 龙头股映射，不依赖任何自选股/持仓过滤。
- **多源快讯**：新浪财经 7×24、华尔街见闻、金十数据，自动去重、合并同题。
- **币圈**：BTC/ETH/SOL/BNB/XRP 24h 行情、恐慌贪婪指数、加密快讯（中文快讯 + 海外 RSS）。
- **大模型摘要**：DeepSeek 输出“三句话 + 板块影响”，每条给出利多/利空/中性判断。
- **数字核对**：模型输出里的每个数字都回源文核对，找不到会在推文里标注，防止编造。
- **定时推送**：工作日本地计划任务或 GitHub Actions，推到微信（Server酱）。

## 数据源

| 来源 | 用途 |
|---|---|
| 新浪财经 7×24、华尔街见闻、金十数据 | 财经快讯（免费公开接口） |
| Binance / OKX | 币圈行情（互相备份） |
| alternative.me | 恐惧贪婪指数 |
| Cointelegraph / The Block RSS | 海外加密头条 |
| 腾讯行情 | A 股交易日判断（可选） |
| DeepSeek | 摘要 |
| Server酱 | 微信推送 |

## 快速开始

要求 Python 3.11+，**核心链路只用标准库**，无需额外依赖。

```bash
git clone https://github.com/<your-name>/market-brief.git
cd market-brief

# 1) 配置凭据（二选一）
#    方法 A：复制 secrets.json.example 为 secrets.json 并填写
#    方法 B：设置环境变量 DEEPSEEK_API_KEY / SERVERCHAN_KEY

# 2) 本地生成（只写文件，不推送）
python main.py --hours 12 --quiet

# 3) 生成并推送微信
python main.py --hours 12 --push --quiet

# 4) 单独看币圈
python crypto.py
```

输出在 `out/`：

- `brief_yyyyMMdd_HHmm.md`：完整版（Markdown）
- `wechat_yyyyMMdd_HHmm.txt`：微信精简版

## 定时运行

### 方式一：Windows 计划任务（本机）

三个时点：

| 任务 | 时间 | 覆盖 |
|---|---|---|
| close | 15:35 | A 股收盘 |
| evening | 21:30 | 欧洲收盘 + 美股盘前 |
| premarket | 08:45 | 整夜行情 + 盘前 |

```powershell
python runner.py close      # 或 evening / premarket
```

`runner.py` 会读取 `state.json` 自动计算本次要抓的时间窗，非交易日跳过，`.lock` 带 PID 存活检测（进程被杀后不会卡死）。

### 方式二：GitHub Actions（云端）

仓库自带 `.github/workflows/brief.yml`，周一到周五自动运行（时间已换算为 UTC）：

| 北京时间 | cron (UTC) |
|---|---|
| 08:45 | `45 0 * * 1-5` |
| 15:35 | `35 7 * * 1-5` |
| 21:30 | `30 13 * * 1-5` |

在仓库 **Settings → Secrets and variables → Actions** 里新增：

- `DEEPSEEK_API_KEY`
- `SERVERCHAN_KEY`

也可以手动触发：**Actions → market-brief → Run workflow**。

> 注意：GitHub 对公开仓库 60 天无活动会自动停用定时工作流，需要重新启用或提交一次代码。

## 目录结构

```
market-brief/
├── main.py           # 入口：抓取 → 打分 → 摘要 → 渲染 → 推送
├── sources.py        # 新浪 / 见闻 / 金十 快讯采集
├── sectors.py        # 31 个板块词表 + 龙头股映射
├── crypto.py         # 币圈行情、恐惧贪婪指数、RSS 快讯
├── compose.py        # 去重、打分、Markdown/微信渲染
├── llm.py            # DeepSeek 摘要 + 数字校验
├── push.py           # 推送适配（Server酱 / 企业微信）
├── creds.py          # 凭据读取（secrets.json 或环境变量）
├── runner.py         # 定时入口（时间窗、交易日、锁）
├── config.json       # 非敏感配置
├── docs/             # 示例输出
└── .github/workflows/brief.yml
```

## 设计取舍

1. **不做自选股过滤**：重要性由事件本身决定，覆盖全市场；自选股容易让没买的板块被漏掉。
2. **数字回源核对**：模型输出里出现的数字必须能在原始快讯中找到，否则在推文里标注 `⚠️ 数字核对`（金融场景里编造数字比漏写更糟）。
3. **只用公开接口**：全部数据源都不需要付费 key，便于复现。
4. **凭据不入库**：`secrets.json` 已加入 `.gitignore`，Actions 使用 Repository Secrets。

## 给别人用（Fork 或直接跑）

> **关于 Server酱**：这是方糖社的第三方服务，每个人都要用**自己的微信**扫码登录
> [sct.ftqq.com](https://sct.ftqq.com) 获取自己的 SendKey，然后把 SendKey 填进自己仓库的
> `SERVERCHAN_KEY`。免费版每天 5 条，本项目的频率（3 条/天）够用。
> 不想用微信推送也可以：项目默认仍会生成 `out/*.md` 和 `out/*.txt`；也可以换企业微信机器人
> （`push.py` 已支持 `wecom`）或自己扩展邮件/Telegram 等渠道。

### 方式 A：GitHub 上 Fork，云端跑（零本地配置、电脑关机也发）

1. 打开仓库，点右上角 **Fork**，用自己的 GitHub 账号建一份副本
2. 在自己 fork 的仓库里点 **Settings → Secrets and variables → Actions → New repository secret**
   添加两条自己的密钥：
   - `DEEPSEEK_API_KEY`（DeepSeek 平台申请的 API key）
   - `SERVERCHAN_KEY`（[Server酱](https://sct.ftqq.com) 微信扫码后获得的 SendKey）
3. 打开 **Actions** 标签页；如果是 fork，GitHub 可能会提示先 **Enable Actions** 并确认
4. 点 **market-brief → Run workflow** 手动跑一次验证
5. 之后周一到周五北京时间 08:45 / 15:35 / 21:30 自动运行

> 密钥要用自己的，不要用别人的；fork 后定时任务如果没跑，检查 Actions 是否启用、密钥名字是否拼对。
> 公开仓库 60 天无活动 GitHub 会自动停用定时任务，提交一次代码或重新启用即可。

### 方式 B：下载到本地跑

```bash
git clone https://github.com/xxxhl777/market-brief.git
cd market-brief
python main.py --hours 12 --quiet
```

需要 Python 3.11+。推送微信需要自己配置 `secrets.json`（参考 `secrets.json.example`），
并确认 `config.json` 里 `"channel": "serverchan"`。

### 费用和限额

- 数据源全部是免费公开接口，不需要付费
- DeepSeek 每次约 3000 输入 token + 800 输出 token，按量计费，每天三次花不了多少钱
- Server酱免费版每天 5 条消息，本项目每天 3 条，正好够用

## 怎么加功能

| 想加什么 | 改哪里 |
|---|---|
| 新增板块 / 关键词 | `sectors.py` 的 `SECTORS` 字典加一行 |
| 新增币种 | `crypto.py` 的 `COINS` 列表 |
| 新增快讯源 | `sources.py` 新增 `fetch_xxx()`，在 `fetch_all()` 里挂上 |
| 摘要风格 / 输出格式 | `llm.py` 的 `SYSTEM` 与 `_payload()`；微信排版在 `compose.py` 的 `render_wechat()` |
| 推送渠道（企业微信 / 邮件） | `push.py` |
| 每天推送时间 | `.github/workflows/brief.yml` 里的 cron（UTC，北京时间 -8 小时） |

流程：改代码 → 本地测试（`python main.py --hours 6 --quiet --no-llm`）→ `git add . && git commit -m "..." && git push`。
推上去之后，GitHub Actions 下一次定时运行会自动用新代码；也可以去 Actions 手动 Run workflow 立即验证。

> 新增密钥时：不要写进 `config.json`，在仓库 Settings → Secrets → Actions 里加；代码里通过 `creds.load()` 或环境变量读取。

## 样例

见 [docs/sample_wechat.txt](docs/sample_wechat.txt) 和 [docs/sample_brief.md](docs/sample_brief.md)。

## 许可

[MIT](LICENSE)
