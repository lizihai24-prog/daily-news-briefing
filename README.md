# ☀️ 每日新闻早报（iPhone 8:00 自动推送版）

每天早上 **08:00（北京时间）** 在云端自动抓取前一天及隔夜的国内外主流媒体新闻，用 **Google Gemini（免费额度）** 翻译外媒、全局去重、按四大板块撰写「精简但有深度」的中文早报，自动发布到专属 **iPhone 网页版** 并通过 **Bark** 弹出锁屏通知。

**全程运行在 GitHub Actions + GitHub Pages 上，零服务器费用，电脑关机完全不受影响。**

---

## 新闻覆盖板块（100% 全中文输出）

| 板块 | 条数 | 内容定位 | 主要来源 |
|---|---:|---|---|
| 🇨🇳 **国内要闻** | 5 条 | 国内时政、宏观政策与重大民生动态 | 中新网、联合早报、中国要闻聚合、南华早报 |
| 🌍 **国际局势** | 5 条 | 地缘政治、外交与全球热点 | 路透社、纽约时报、英国广播公司、英国卫报、半岛电视台等 |
| 🤖 **AI 前沿（加量）** | **10 条** | 大模型、AI 智能体、算力芯片、开源生态与融资动态 | 量子位、中文/全球 AI 资讯、爱范儿、AI 深度快讯、麻省理工科技评论、谷歌/OpenAI/开源社区官博等 |
| 💻 **科技动态** | 5 条 | 全球科技巨头、半导体硬件与互联网平台 | 彭博科技、纽约时报科技、硅谷创投网、前沿科技网、IT之家等 |
| 💹 **全球财经（外媒）** | 6 条 | 央行政策、全球股债、大宗商品与企业财报 | 彭博社、金融时报、华尔街日报、美媒财经、市场观察、英国广播公司财经 |

> 可随时编辑 `config/feeds.json` 增删新闻源或调整每个板块的精选条数。

---

## 5 分钟零成本上线指南（电脑关机后也能每天 8 点收到）

### 第 1 步：iPhone 安装 Bark（30 秒）
1. 在 iPhone 的 App Store 搜索并免费安装 **Bark**（作者 Finb）。
2. 打开 App，允许通知权限。
3. 复制首页显示的推送链接，格式类似：`https://api.day.app/AbCdEf123456/`（保存备用）。

### 第 2 步：免费获取 Gemini API Key（1 分钟）
1. 打开 [Google AI Studio API Key 页面](https://aistudio.google.com/apikey) 并用 Google 账号登录。
2. 点击 **Create API key**，复制生成的 Key（免费额度每天运行一次绰绰有余）。

### 第 3 步：上传本项目到你的 GitHub 仓库（2 分钟）
1. 登录 GitHub，点击右上角 **+** → **New repository**。
2. 仓库名填 `daily-news-briefing`，可见性选 **Public**（注：GitHub 免费账号的 Pages 功能需要 Public 仓库；你的 API Key 和 Bark 地址放在加密 Secrets 里，外人完全看不到）。
3. 在本机打开终端，进入本项目目录执行（如果是这台电脑首次用 Git，先运行前两行配置名字和邮箱）：
   ```bash
   git config --global user.name "你的名字"
   git config --global user.email "你的GitHub邮箱"

   git init
   git branch -M main
   git add .
   git commit -m "init: daily news briefing"
   git remote add origin https://github.com/你的GitHub用户名/daily-news-briefing.git
   git push -u origin main
   ```

### 第 4 步：在 GitHub 填入 2 个加密 Secret 并开启 Pages（1 分钟）
1. 进入你的 GitHub 仓库 → **Settings** → 左侧 **Secrets and variables** → **Actions** → 点击 **New repository secret**，依次添加：
   - Name: `GEMINI_API_KEY` → Secret: 粘贴第 2 步的 Gemini Key
   - Name: `BARK_URL` → Secret: 粘贴第 1 步的 Bark 推送链接
2. 左侧 **Pages** → **Build and deployment** → **Source** 选择 **GitHub Actions**。

### 第 5 步：立即手动试跑一次！
1. 打开仓库顶部的 **Actions** 标签页。
2. 左侧选择 **Daily News Briefing (08:00 BJT)** → 点击右侧 **Run workflow** → 绿色 **Run workflow**。
3. 等待约 1 分钟，你的 iPhone 就会收到第一条 **☀️ 每日早报** Bark 推送！点开通知就能直接在 Safari 里阅读排版清爽的完整早报（也可以点击 Safari 底部「分享 → 添加到主屏幕」，变成独立小 App）。

之后你什么都不用管，**就算电脑关机**，每天早上 07:50–08:00 左右 iPhone 都会准时收到当天早报。

---

## 本地运行与调试

无需安装任何第三方依赖（纯 Python 3 标准库）：

```bash
# 无 Key 预览模式（测试实时 RSS 抓取 + 网页生成）
python -m src.main --no-ai --skip-push

# 配置 .env 后本地完整试跑（含 Gemini 总结 + Bark 推送）
cp .env.example .env
# 填入 GEMINI_API_KEY 和 BARK_URL
python -m src.main
```

生成的网页位于 `docs/index.html`，双击用浏览器即可查看。

---

## 常见问题

- **为什么定时设为 `40 23 * * *`（北京时间 07:40）而不是 `0 0 * * *`（08:00）？**
  UTC 00:00 是全球 GitHub Actions 最拥挤的整点高峰，经常排队延迟 15–40 分钟。提前设在 UTC 23:40，加上几分钟排队和 1 分钟运行，推送正好落在 **07:50–08:00** 之间。如需调整时间，直接改 `.github/workflows/daily-news.yml` 里的 `cron` 即可。
- **如果以后某个 Gemini 模型下线怎么办？**
  代码内置了多层模型降级（`gemini-3.8-flash` → `gemini-3.5-flash-lite` → 自动调用 Gemini Models API 动态发现最新可用 Flash 模型），无需手动维护。
- **如果国内手机网络偶尔打开 GitHub Pages 较慢怎么办？**
  Bark 通知正文已经直接展示了最重要的 4 条「今日核心速览」；另外也可以把本仓库免费一键关联到 **Cloudflare Pages**（只需指定输出目录为 `docs`），并在 GitHub 仓库 Variables 里加一个 `BRIEFING_BASE_URL` 指向 Cloudflare Pages 地址，国内移动网络秒开。
