# Insight Agent

> 面向个人商家和小型团队的本地电商经营分析智能体

Insight Agent 是一个以中文对话为入口的本地电商数据分析应用。它可以读取订单 CSV/Excel 文件，自动识别字段、检查数据质量、计算经营指标，并生成可下载的分析报告。

项目将确定性的订单统计放在本机完成，同时保留联网搜索、通用 AI 问答、数据库查询和知识库检索能力。即使不配置大模型，核心订单分析功能仍可独立使用。

## 项目亮点

- **对话式操作**：通过中文提问完成分析，不要求用户掌握 SQL 或 Python。
- **自动识别表格**：识别常见订单号、时间、金额、退款、商品和店铺字段。
- **经营指标完整**：提供订单数、销售额、客单价、退款率、趋势和排行。
- **数据质量可见**：检查重复订单、错误日期、无效金额、退款超额和字段缺失。
- **统计口径可控**：支持字段映射、日期筛选、去重策略和异常阈值设置。
- **多文件分析**：支持跨平台、跨月份、跨店铺汇总及跨文件订单去重。
- **报告可交付**：支持导出 Markdown/PDF，并保留历史版本用于趋势对比。
- **本地优先**：订单指标由本地 Python 计算，默认服务只允许本机访问。
- **响应式界面**：适配桌面端和移动端浏览器。

## 主要功能

### 电商数据分析

- 支持 `.csv`、`.xlsx`、`.xls` 文件。
- 自动计算订单量、销售额、退款额、退款率和客单价。
- 自动生成月度趋势、商品贡献、店铺表现和经营提醒。
- 支持按月份、日期范围、商品或退款主题进行聚焦分析。
- 支持无去重、完全重复行、订单号、店铺与订单号四种去重口径。
- 支持多文件汇总和跨文件订单去重。

### 数据质量检查

每个文件都会生成质量评分、等级和问题清单，主要包括：

- 原始行数和实际参与分析的行数
- 完全重复行和重复订单号
- 无法解析的日期或金额
- 负销售金额和退款大于销售金额
- 关键字段缺失
- 自动识别字段和人工确认字段
- 文件内及跨文件去重结果

### 智能体工作台

- 中文聊天和快捷任务模板
- 文件选择和拖放上传
- WebSocket 实时任务进度
- 最近会话本地保存
- 数据分析侧边栏
- Markdown/PDF 报告导出
- 报告历史、趋势对比和历史清理

## 快速开始

### 环境要求

- Windows 10/11
- Python 3.10 或更高版本
- Node.js（仅用于 JavaScript 语法检查，运行项目不是必需项）

### 1. 获取项目

```powershell
git clone https://github.com/<你的GitHub用户名>/insight-agent.git
cd insight-agent
```

### 2. 创建环境并安装依赖

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 3. 创建配置文件

```powershell
Copy-Item .env.example .env
```

核心订单分析不依赖大模型。需要 AI 问答或联网搜索时，再按需填写 `.env`：

```env
OPENAI_BASE_URL=模型服务接口地址
OPENAI_API_KEY=模型服务密钥
LLM_QWEN_MAX=模型名称
TAVILY_API_KEY=Tavily搜索密钥
```

其他模型、MySQL 和 RAGFlow 配置请参考 `.env.example`。

### 4. 启动项目

双击项目根目录的 `start.bat`，或者运行：

```powershell
.\.venv\Scripts\python.exe .\api\server.py
```

浏览器访问：

```text
http://127.0.0.1:8000
```

接口文档：`http://127.0.0.1:8000/docs`

停止服务时，在启动窗口按 `Ctrl+C`。

## 使用方法

1. 打开系统后新建对话。
2. 上传订单 CSV 或 Excel 文件。
3. 打开“数据分析”，查看字段识别、质量评分和经营指标。
4. 表头识别不正确时，在“分析口径”中手动设置字段映射。
5. 根据业务需要选择去重策略、日期范围和异常阈值。
6. 输入问题，例如“分析最近三个月销售趋势”。
7. 导出 Markdown 或 PDF 报告，并在历史记录中对比版本。

## 推荐数据格式

每行建议表示一条订单或订单明细：

| 业务含义 | 常见列名示例 | 必要性 |
| --- | --- | --- |
| 订单号 | 订单号、订单编号、`order_id` | 推荐 |
| 下单时间 | 下单时间、支付时间、`created_at` | 推荐 |
| 销售金额 | 实付金额、成交金额、`sales_amount` | 必需 |
| 退款金额 | 退款金额、`refund_amount` | 可选 |
| 订单状态 | 订单状态、`status` | 可选 |
| 商品名称 | 商品名称、商品标题、`product_name` | 可选 |
| 店铺名称 | 店铺名称、渠道、`store_name` | 多店分析推荐 |

单个上传文件最大为 50 MB。复杂表头、公式和合并单元格建议先整理成普通二维表格。

## 统计口径

| 去重方式 | 说明 |
| --- | --- |
| `none` | 不去重，适合每行都是独立明细的数据 |
| `exact` | 移除字段完全相同的重复行，默认且最保守 |
| `order_id` | 按订单号保留首次出现记录，支持跨文件去重 |
| `store_order_id` | 在同一店铺内按订单号去重 |

跨文件去重按照文件名排序后的首次出现顺序处理。同一订单在不同文件中的金额不一致时，应先确认数据来源优先级。

## 项目结构

```text
agent/                 智能体编排与模型调用
api/server.py          FastAPI 服务和业务接口
api/data_profiler.py   表格识别、质量检查、去重和经营指标
api/analysis_report.py Markdown/PDF 报告生成
api/monitor.py         WebSocket 任务进度
prompt/                智能体提示词
tools/                 搜索、数据库、知识库和文件工具
web/index.html         页面结构
web/app.js             前端交互和数据展示
web/styles.css         桌面端与移动端样式
tests/                 自动化测试
updated/               本地上传文件和分析设置（不提交 Git）
output/                本地报告和历史记录（不提交 Git）
start.bat              Windows 一键启动脚本
```

## API 概览

| 方法 | 地址 | 用途 |
| --- | --- | --- |
| `GET` | `/api/health` | 服务健康检查 |
| `POST` | `/api/upload` | 上传会话文件 |
| `GET` | `/api/tasks/{thread_id}/data-profiles` | 文件画像和跨文件分析 |
| `GET/PUT` | `/api/tasks/{thread_id}/analysis-config` | 读取或保存分析口径 |
| `POST` | `/api/tasks/{thread_id}/analysis-export` | 导出 Markdown/PDF 报告 |
| `GET` | `/api/tasks/{thread_id}/analysis-history` | 报告历史和趋势 |
| `POST` | `/api/task` | 提交智能体任务 |
| `WS` | `/ws/{thread_id}` | 实时任务进度 |

## 开发与测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m py_compile api\server.py api\data_profiler.py api\analysis_report.py
node --check web\app.js
```

## 隐私与安全

- 服务默认绑定 `127.0.0.1`，不会主动开放到局域网或公网。
- `.env` 包含 API 密钥，已通过 `.gitignore` 排除，禁止提交到版本库。
- 不要在截图、日志、Issue 或聊天记录中公开 API 密钥。
- 上传数据存放在本机 `updated/`，报告存放在本机 `output/`。
- 订单指标计算在本地完成，不需要把订单文件发送给大模型。
- 启用联网问答、外部数据库或 RAGFlow 后，数据流向取决于对应第三方服务。
- 如果密钥曾被公开，请立即在服务商后台撤销并重新生成。

## 当前限制

- 当前版本面向单机使用，没有账号、权限和多人数据隔离。
- 不建议未经鉴权和安全加固就直接部署到公网。
- 会话列表主要保存在浏览器本地存储中，清理浏览器数据后可能丢失列表。
- 特殊平台表头可能需要手动进行字段映射。
- PDF 效果会受到本机字体和文档组件影响。
- 文件越大，浏览器展示和分析耗时越长。

## 后续计划

- 增加可视化密钥配置向导
- 增加更多电商平台字段模板
- 增加经营看板和图表导出
- 增加账号权限和多用户隔离
- 增加 Docker 部署方式
- 增加更多自动化测试和示例数据

## 项目来源

本项目是在一个开源智能研究项目基础上完成的二次开发版本，新增并强化了电商订单分析、数据质量检查、多文件汇总、统计口径配置、报告导出、历史对比和中文响应式界面。

原项目版权归原作者所有。公开发布和二次分发时，请保留仓库中的 `LICENSE` 文件及其原始版权声明。

## License

本项目遵循 [MIT License](LICENSE)。

