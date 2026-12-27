# TestFlow · 一体化自动化测试平台

TestFlow 是一个用于验证其他软件系统的轻量级自动化测试平台。单元、接口、浏览器 UI 和性能测试共用一套执行、结果存储、报告和 Web 控制台。TaskFlow 是随项目提供的演示被测应用。ERP 是一个外部系统接入示例，保留只读巡检用例，不构成平台独立的功能模块。

> 当前版本：`0.1.0`（本地单机版，Windows 上完成端到端验证，详见「验证结果」）。

![TestFlow 质量总览](docs/screenshots/dashboard.png)

---

## 1. 能力总览

| 测试类型 | 实现方式 | 示例套件规模 | 每次运行的目标 |
| --- | --- | --- | --- |
| 单元测试 | pytest，纯函数 / 业务规则 | 51 个用例 | 字段清洗、枚举与日期校验、常量一致性，不依赖数据库/网络 |
| 接口测试 | pytest + httpx，REST 契约测试 | 41 个用例 | 健康检查、列表/筛选/搜索、增删改查、422/404、统计一致性 |
| UI 自动化测试 | pytest + Playwright（Chromium 内核） | 8 个用例 | 首页加载、新建、搜索、状态切换、删除、表单校验、筛选标签、移动端布局 |
| 性能测试 | 内置 asyncio + httpx 压测引擎，YAML 场景 | 2 个场景 / 9 个 SLA 检查点 | 并发读、读写混合，统计 RPS、延迟分位、错误率并与阈值比较 |
| 外部系统示例（ERP） | pytest + httpx + Playwright，通用测试账号 | 19 个用例（13 接口 + 6 UI） | 展示外部目标系统的登录、权限、菜单、用户查询和浏览器检查流程 |

平台层（不属于四类业务套件）：

- **一键执行**：CLI `testflow run unit|api|ui|perf|all`，或 Web 控制台按钮触发。`all` 运行四类通用套件。`suites/erp` 是一个外部系统接入示例，保留 CLI/API 执行入口，不作为平台独立导航模块。
- **环境隔离**：接口 / UI / 性能每次运行自动拉起一个独立的 TaskFlow 实例（空闲端口 + 独立 SQLite 数据库 + 独立日志），结束后回收；也可通过 `TESTFLOW_BASE_URL` 指向外部被测系统。
- **统一结果模型**：pytest 的 JUnit XML 与性能检查点被归一化成同一种用例记录，写入 SQLite（`runs` / `cases` 两张表）。
- **可视化**：FastAPI + Jinja2 + 原生 JS 的控制台提供质量总览、被测系统、测试账号、测试套件、执行记录和性能图表。每次运行生成一份可离线分享的 HTML 报告。
- **可追溯产物**：每次运行保留 JUnit XML、pytest 原始日志、性能原始结果 JSON、UI 截图、被测系统日志等。

---

## 2. 快速开始

### 环境要求

- Windows 10/11（本项目主要验证环境）；Python 3.10+（验证版本 3.10.6）。Linux/macOS 也可运行，需自备浏览器（见「常见问题」）。
- 一个 Chromium 内核浏览器：Microsoft Edge 或 Google Chrome（仅 UI 自动化测试需要；本机使用系统 Edge）。
- 首次准备环境时需要能访问 PyPI 或镜像站（`scripts\setup.bat` 默认使用清华镜像，失败自动回退官方源）。

### 方式 A：Windows 脚本（推荐；新电脑无需手工装依赖）

```bat
scripts\start.bat     :: 缺环境会自动 setup；然后启动 Web 控制台（默认 http://127.0.0.1:8600）
scripts\setup.bat     :: 也可单独运行：创建/修复 .venv 并安装依赖（只需一次，有网）
```

**把项目拷到另一台 Windows 电脑时**：

- 整个文件夹直接拷走即可。`.venv` 一起拷过去也没关系：若它来自旧电脑而无法启动（`pyvenv.cfg` 指向的 Python 不存在、解释器版本/依赖不匹配），`start.bat` 会检测到并**自动删除、重建 `.venv`、按 `requirements.txt` 的锁定版本重装依赖、自检，然后启动**。不想带 `.venv` 可在拷贝时排除它，首次运行同样会自动创建。
- 新电脑需要：Windows 10/11、Python 3.10+（安装时勾选 “Add python.exe to PATH”，或装有 `py` 启动器）、Edge 或 Chrome、首次准备时能联网。若找不到 Python，脚本会停下并提示下载地址；浏览器缺失时 `doctor` 会提示，可执行 `.\.venv\Scripts\python.exe -m playwright install chromium` 补装。
- 建议拷贝前删除 `data\` 与 `artifacts\`，这样新电脑从干净历史开始；想保留历史记录则一并复制。**注意 `artifacts\` 中可能有 ERP 截图等业务页面数据，对外分享前请按数据管理要求处理。**
- **本机已经实测过换机路径**：把源码连同旧 `.venv` 拷到一个独立目录，并把副本虚拟环境的 `pyvenv.cfg` 故意指向不存在的 Python 模拟换机 → `scripts\start.bat --help` 自动重建环境并成功执行；接着 `scripts\test-all.bat` 在该隔离环境里 **40 条平台自测 + 四类内置套件 109 条全部通过**（约 29.4 秒）。前提是这台“新电脑”有网（本次由镜像站安装依赖）。
- ERP 示例需要网络可达目标地址和有效测试账号。账号密码可以在“测试账号”页保存。Windows DPAPI 密文在不同 Windows 用户之间不可直接解密，迁移用户后需重新保存凭据。

启动后打开：

- Web 控制台：<http://127.0.0.1:8600>
- 示例被测系统 TaskFlow：<http://127.0.0.1:8601>（随控制台自动启动，控制台退出时一并停止）

`scripts\test-all.bat` 会先跑平台自测，再依次执行全部四类内置套件（**不含**真实 ERP 套件）。

如需运行 ERP 接入示例，可通过命令行指定已保存的测试账号：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m testflow run erp --account-id <账号ID>
```

### 方式 B：手动命令（推荐，便于理解每一步）

```powershell
# 1) 在项目根目录创建虚拟环境并安装依赖
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
# 国内网络慢时可加镜像：
#   -i https://pypi.tuna.tsinghua.edu.cn/simple --trusted-host pypi.tuna.tsinghua.edu.cn
# 如果机器上没有 Edge/Chrome，再安装 Playwright 自带 Chromium（约需数百 MB）：
#   .\.venv\Scripts\python.exe -m playwright install chromium

# 2) 自检（依赖、YAML、示例系统、浏览器）
.\.venv\Scripts\python.exe -X utf8 -m testflow doctor

# 3) 二选一：
.\.venv\Scripts\python.exe -X utf8 -m testflow serve    # 启动 Web 控制台（8600）+ 示例系统（8601）
.\.venv\Scripts\python.exe -X utf8 -m testflow run all  # 命令行直接跑全部套件

# 4) 可选：运行 ERP 外部系统接入示例（从“测试账号”页获取账号 ID）
.\.venv\Scripts\python.exe -X utf8 -m testflow run erp --account-id <账号ID>
```

> `-X utf8` 可避免 Windows 终端代码页导致的符号输出问题；`testflow.cli` 内部也已对管道输出做 UTF-8 兜底。
> 本项目不是必须 `pip install -e .`；如果希望直接使用 `testflow` 命令，可在项目根执行 `.\.venv\Scripts\python.exe -m pip install -e .`。
> 可以在控制台「测试账号」页面保存账号密码。Windows 上密码使用 DPAPI 按当前用户加密，测试运行时才解密并传给子进程。未保存密码的账号可使用备用环境变量。

---

## 3. 使用指南

### 3.1 Web 控制台

| 页面 | 路径 | 内容 |
| --- | --- | --- |
| 质量总览 | `/` | 最近执行通过率、累计执行数、平均耗时、四类通用套件和最近执行记录 |
| 测试套件 | `/suites` | 单元、接口、UI 和性能套件的说明、最近结果及运行入口 |
| 被测系统 | `/systems` | 目标地址、测试环境、健康检查路径和套件模板 |
| 测试账号 | `/accounts` | 保存各被测系统的测试账号，供接口和 UI 用例使用 |
| 测试智能体 | `/agent` | 用自然语言检查系统、生成模板、运行测试和分析结果 |
| 执行记录 | `/runs` | 全部运行记录，支持 `?suite=unit&status=failed` 筛选（也有筛选下拉框，自动提交） |
| 运行详情 | `/runs/{run_id}` | 状态、用例统计、耗时；单元/接口/UI 用例明细；性能场景指标/阈值/分步统计/趋势图；产物列表与日志摘录 |
| 独立报告 | `/runs/{run_id}/report` | 该次运行的自包含 HTML 报告（离线可看） |
| 产物下载 | `/runs/{run_id}/artifacts/{文件名}` | 下载本次运行目录内的产物（如 `junit.xml`、`pytest.log`、截图、`perf_result.json`） |

交互要点：

- 点击「运行」按钮会 `POST /api/runs`，后台线程执行，随后自动跳到运行详情页。详情页每 1.5 秒轮询 `/api/runs/{id}`，终态后自动刷新出完整结果；总览/套件/记录页在有任务运行时也会轮询并在结束后刷新。
- **同一时间只允许一个测试运行在执行**（全局线程锁 + 活动任务检查）；重复提交会得到 `409` 并弹出提示，不排队。`run all` 会依次生成并执行 4 条运行记录。
- 选择被测系统后，账号选择器提供该系统的账号和通用账号。接口和 UI 用例可以使用所选账号执行各自的登录流程。
- 测试套件页随所选系统更新入口和最近结果。选中账号时，接口和 UI 的最近结果按该账号筛选。「运行已配置套件」执行该系统已配置入口的套件。

### 3.4 测试智能体

打开 `/agent` 后，可以选择被测系统和测试账号，再用自然语言输入测试需求。当前版本支持检查健康接口、生成 API/UI/性能测试模板、提交接口/UI/性能测试、查看最近结果、分析失败原因和比较最近运行的通过率。

示例请求如下：

```text
检查当前系统连通性
生成当前系统的测试模板
运行接口测试
查看最近测试结果
分析失败原因
```

智能体通过平台工具调用测试运行器，账号密码不会写入对话任务或结果。当前规则引擎不需要外部模型 API Key，后续可以在相同工具接口上接入大模型提供商。
- 控制台默认只监听 `127.0.0.1`，**没有登录鉴权**，请勿直接暴露到公网。
- 机器可读 API：`GET /api/health`、`GET /api/active`、`POST /api/runs`、`GET /api/runs/{id}`；FastAPI 自带的 Swagger 文档在 `/api/docs`。

### 3.2 命令行

```text
testflow serve [--host 127.0.0.1] [--port 8600] [--no-demo]
testflow run {unit,api,ui,perf,erp,all}
testflow list [--limit 15]
testflow doctor
testflow --version
```

典型输出（本机一次真实全量运行）：

```text
▶ 依次运行全部测试套件：单元测试 → 接口测试 → UI 自动化测试 → 性能测试
✓ [PASSED] 单元测试 · 51/51 通过 · 0.73s · R20261226-183054-d29d
✓ [PASSED] 接口测试 · 41/41 通过 · 2.90s · R20261226-183055-8e6b
✓ [PASSED] UI 自动化测试 · 8/8 通过 · 7.48s · R20261226-183058-26c9
✓ [PASSED] 性能测试 · 9/9 通过 · 20.31s · R20261226-183105-ba1c
全部完成：4 个套件全部通过，总耗时 31.6s
```

- 有套件未通过时进程退出码为 `1`，失败用例会列出中文标题与失败原因，适合接入 CI 作为质量门禁。
- 未指定系统的 `all` 运行四类内置套件（unit → api → ui → perf）。指定被测系统后，`all` 只运行该系统已配置的入口。ERP 示例用 `testflow run erp` 单独执行。
- 菜单说明：`serve --no-demo` 不自动启动示例系统（适合只把 TestFlow 当外部被测系统的控制台）；`serve --port` 修改控制台端口（示例系统端口用环境变量 `TESTFLOW_DEMO_PORT` 调整）。

### 3.3 环境变量

| 变量 | 默认值 | 作用 |
| --- | --- | --- |
| `TESTFLOW_BASE_URL` | 空 | 指定外部被测系统根 URL；设置后接口 / UI / 性能测试不再自动启动示例系统（仍要求该 URL 的 `/health` 返回 200） |
| `TESTFLOW_HOST` / `TESTFLOW_PORT` | `127.0.0.1` / `8600` | Web 控制台监听地址与端口（`serve --host/--port` 优先） |
| `TESTFLOW_DEMO_PORT` | `8601` | 控制台托管的常驻示例系统端口 |
| `TESTFLOW_DATA_DIR` | `<项目>/data` | 数据目录（SQLite 位于其中） |
| `TESTFLOW_DB` | `<DATA_DIR>/testflow.db` | 平台数据库文件 |
| `TESTFLOW_ARTIFACTS_DIR` | `<项目>/artifacts` | 运行产物与报告根目录（`runs/`、`reports/`） |
| `TESTFLOW_TZ` | `Asia/Shanghai` | 界面展示时间所用时区 |
| `TESTFLOW_PYTEST_TIMEOUT` | `300` | 单次 pytest 套件执行超时秒数 |
| `TESTFLOW_BROWSER_CHANNEL` | 依次尝试 `msedge`、`chrome`、Playwright 自带 Chromium | UI 测试使用的浏览器通道，如 `msedge` / `chrome` |
| `TESTFLOW_HEADED` | 空（无头） | 设为 `1` / `true` 时有界面运行浏览器，便于观察调试 |
| `ERP_BASE_URL` | `http://172.18.20.158` | 真实 ERP 根地址（真实系统套件专用，与 `TESTFLOW_BASE_URL` 相互独立） |
| `ERP_USERNAME` | `admin` | ERP 登录账号（默认使用文档中的 Web 端超级管理员账号） |
| `ERP_PASSWORD` | 空 | ERP 示例账号的备用密码环境变量。也可在「测试账号」页面安全保存密码 |
| `ERP_ROLE_ID` | `1` | 登录请求携带的角色 ID，与当前验证环境的管理员角色一致 |
| `ERP_TIMEOUT` | `20.0` | 业务接口单次请求超时秒数（非法值自动回落到 20.0） |

控制台「测试账号」页面可配置不同被测系统的登录身份，并可关联目标系统。账号密码使用 Windows DPAPI 在本机加密保存，也支持备用环境变量。运行 API、UI 或外部系统套件时可从页面顶部选择账号；pytest 子进程收到 `TESTFLOW_ACCOUNT_USERNAME`、`TESTFLOW_ACCOUNT_PASSWORD`、`TESTFLOW_ACCOUNT_ROLE_ID`。特定套件可以继续使用对应系统的登录变量。运行详情和报告记录所选账号名称与用户名，不记录密码。

---

## 4. 五类测试怎么工作（四类内置 + ERP 只读）

### 4.1 单元测试（`suites/unit`）

- 位置：`suites/unit/test_rules.py`，被测对象是 `demo_sut/rules.py` 中的纯函数：标题、描述、优先级、状态、标签、截止日期。
- 51 个用例覆盖：合法值、边界值（80/500/20 字符）、非法值与异常类型、枚举大小写严格性、YAML 中 `2030-02-29` 之类的真实日期与非法日期、空值清空语义、常量一致性。
- 不启动任何服务器、不读写数据库，毫秒级完成。

### 4.2 接口测试（`suites/api`）

- 位置：`suites/api/test_health_and_list.py`、`test_task_crud.py`、`test_validation.py`。
- 用 `httpx` 对真实 HTTP 服务发请求；`conftest.py` 的 `api_client` 基于被测系统 URL，`task_factory` 统一创建并登记清理测试数据，避免污染。
- 41 个用例覆盖：健康检查、初始统计与种子任务、状态/优先级筛选、关键字搜索（标题+描述）、组合筛选与未知参数、创建默认值与全字段、部分更新、清空截止日期、删除及删除后 404、统计一致性、422 字段校验（10 组创建 + 11 组更新 + 2 组列表参数化）、405 方法不允许、非法 JSON 请求体等。
- 运行行为：每次运行使用 `--no-seed` 的空库实例；用例自建所需数据，互不依赖；查询类用例对空列表或种子数据均成立。

### 4.3 UI 自动化测试（`suites/ui`）

- 位置：`suites/ui/test_taskflow_ui.py` + `suites/ui/conftest.py`。
- Playwright 驱动系统 Edge/Chrome（Chromium 内核）；默认 `1366×900` 视口、无头模式。每个用例独立浏览器上下文；`wait_loaded` 等真实页面就绪；控制台错误与 `pageerror` 会被收集，正常路径要求零控制台错误。
- 8 个场景：首页信息与无横向溢出、新建任务（含面板交互与卡片内容）、实时搜索、勾选完成/恢复、删除任务、空表单校验提示、按状态标签筛选、移动端（390×844）布局；关键页面截图自动保存到本次运行的 `screenshots/`；失败时额外保存 `FAILED-<test>.png`。
- 自动等待：对异步刷新列表的断言使用 Playwright `expect` / `wait_for_function`，避免竞态。

### 4.4 性能测试（`suites/performance/scenarios.yaml` + `testflow/perf.py`）

- 场景由 YAML 定义，`testflow run perf` 自动启动独立实例后执行，默认两个场景：

| 场景 | 预热 / 采样 / 并发 | 步骤配比 | SLA 阈值 |
| --- | --- | --- | --- |
| 任务列表读取 `task-list-read` | 2s / 8s / 20 | 读取列表 7 : 按状态筛选 3 | 错误率 = 0%、P95 ≤ 500ms、P99 ≤ 800ms、吞吐 ≥ 20 RPS |
| 任务写入与查询混合 `task-write-mix` | 1s / 8s / 6 | 创建普通任务 4 : 读列表 3 : 筛选 2 : 创建高优任务 1 | 错误率 ≤ 1%、P95 ≤ 800ms、吞吐 ≥ 5 RPS |

- 引擎：`asyncio` 调度 + `httpx.AsyncClient` 连接池；每个并发 worker 在预热期间发送的请求**不计入统计**，预热结束后清零并开始采样；按 1 秒滑动/分桶生成时间序列，用于 RPS 与 P95 趋势图。
- 以上默认阈值是**可移植的演示基线**，刻意给不同性能的电脑、杀毒软件扫描和后台任务留了余量：在一台新拷贝的隔离虚拟环境里实测曾出现读场景约 167 RPS、P95 ≈ 346ms、P99 ≈ 568ms 的抖动，放宽后仍能通过。它们不是硬件性能验收承诺；请在目标机器上采样后按自己的 SLA 收紧（例如 `p95_ms: 250`、`p99_ms: 500`、`min_rps: 30`），并在可信负载下做性能回归。
- 统计口径：吞吐 = 成功请求数 / 采样秒数（`rps`）；延迟按 `p50/p95/p99/max/avg` 最近秩分位；错误包括状态码不在 `expect_status`、网络异常、超时；错误率 = 失败请求 / 总请求 × 100%。
- 检查点：每个场景必有「成功请求数 ≥ 1」；阈值中每个键生成一个检查项（`error_rate_pct` / `p95_ms` / `p99_ms` / `avg_ms` / `max_ms` / `min_rps`）。检查项与场景用例一样进入统一的 `cases` 表，任一不允许即整个性能套件 `failed`。
- 占位符（每次请求发送前渲染）：`{uuid}`（32 位十六进制）、`{uuid:N}`（N 位）、`{seq}`（全局自增序号）、`{rand_int:a-b}`。用于写入场景生成唯一标题，避免唯一约束冲突。
- 原始指标落在 `artifacts/runs/<id>/perf_result.json`；Web 详情与报告渲染每个场景的指标卡、SLA 检查列表、趋势图、分步统计与错误摘要。
- **自定义场景**：在 YAML 的 `scenarios:` 列表里新增一项即可，字段如下：

```yaml
scenarios:
  - id: my-scenario                 # 必填，唯一；用于用例名前缀与图表 key
    name: 我的场景                   # 必填，展示名
    description: 场景目的说明         # 可选
    warmup_seconds: 1               # 可选，默认 1
    duration_seconds: 5             # 可选，默认 8
    concurrency: 5                  # 可选，默认 10
    request_timeout_seconds: 5      # 可选，默认 5
    think_time_ms: [10, 30]          # 可选，每次请求后的随机思考时间范围
    thresholds:                     # 可选；每个键变成一个 SLA 检查点
      error_rate_pct: 1
      p95_ms: 400
      min_rps: 10
    steps:                          # 至少 1 个
      - name: 读取列表               # 步骤名（分步统计用）
        method: GET                 # GET/POST/PUT/PATCH/DELETE/HEAD/OPTIONS
        path: /api/tasks            # 必填，以 / 开头
        params: {status: doing}     # 可选 query 参数
        json: {title: "任务 {uuid:8}"}  # 可选 JSON 请求体
        weight: 3                   # 可选权重（默认 1）
        expect_status: [200]        # 可选，默认 [200]；应为整数列表
```

  修改阈值即可把 SLA 变成可追溯到用例的失败项；也可以在 `testflow/perf.py` 的 `THRESHOLD_KEYS` 内扩展指标名称。

### 4.5 ERP 外部系统接入示例（`suites/erp`）

这是接入用户提供的真实部署系统后新增的套件，**不是 TaskFlow 演示的一部分**：

- 目标：`http://172.18.20.158` 的「ERP（资源协同）管理平台」（Vue + Element UI，接口前缀 `/prod-api`）。通过通用“被测系统”和“测试账号”配置选择地址、账号与角色。
- 位置：`suites/erp/conftest.py`、`test_api_readonly.py`（13 条 API 用例）、`test_ui_readonly.py`（6 条 Playwright 用例）。共 **19 个用例**，中文标题通过根 `conftest.py` 注入报告。
- 接口只读面：登录返回管理员令牌；无令牌 / 伪造令牌访问用户信息被业务拒绝；管理员身份、角色与权限；菜单路由、角色列表、用户列表第一页 / 第二页 / 按登录账号搜索 / 按角色过滤；部门树与公开的登录页品牌配置。
- 浏览器只读面：登录页渲染与无控制台错误；超级管理员登录后进入「系统管理 → 用户管理」，校验分页、侧栏业务模块；账号搜索；翻到第二页；未登录访问首页被重定向到登录页。
- **只读边界**：除用账号换取会话令牌外，不调用新增、修改、删除、重置密码、启停用户等写接口；不跑性能压测（不对此共享环境施压）。登录本身可能产生服务端会话与审计记录。单元测试暂不适用（未取得 ERP 源码）。
- 运行方式：通过 CLI `testflow run erp` 或对应 API 运行 ERP 示例套件。`all` 不包含此示例；可选择已保存的通用测试账号，未配置账号时使用 ERP 环境变量。
- 运行产物：与内置套件同样生成 JUnit XML、pytest 日志、HTML 报告与截图；截图在 `artifacts/runs/<run_id>/screenshots/`（可能包含目标系统的页面数据，请按数据管理要求处理）。
- 更详细的接入核实与边界说明见 [ERP 只读测试接入说明](docs/erp-target-notes.md)。

---

## 5. 示例被测系统 TaskFlow

TaskFlow 是 `demo_sut/` 里的任务管理 Web 应用（FastAPI + SQLite + 原生 HTML/CSS/JS），启动方式：

```powershell
.\.venv\Scripts\python.exe -m demo_sut --port 8601 --db artifacts\demo_sut.db --seed
```

- 功能：新增任务（标题必填、描述、优先级、状态、截止日期、标签）、列表/按状态筛选/按优先级筛选/关键字搜索、勾选完成与恢复、删除、统计卡片、完成后自动刷新筛选（如 done 列表内取消完成会从当前列表消失）。
- 种子数据：首次使用空库时插入 6 条示例任务（4 条待办、1 条进行中、1 条已完成）；若数据库已有数据则不再重复插入。
- 主要接口：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | `{"status":"ok"}` |
| GET | `/api/tasks?status=&priority=&q=` | 列表 + 总数 + 各状态数量；查询参数非法返回 422 |
| POST | `/api/tasks` | 创建（201，Location 头） |
| GET / PUT / DELETE | `/api/tasks/{id}` | 详情 / 部分更新（只更新提供的字段）/ 删除（204） |
| GET | `/api/tasks/stats` | 各状态任务数量 |
| GET | `/docs` | FastAPI 自动文档（示例被测系统自带，仅启动 `demo_sut` 后可访问） |

- 数据模型要点：标题去首尾空白、≤80 字；描述 ≤500；优先级仅 `low|medium|high`；状态仅 `todo|doing|done`；标签 ≤20 字；截止日期 `YYYY-MM-DD` 且必须真实存在；多个非法字段返回 422 及字段级详情；不存在的 id 统一 404「任务不存在」。
- 平台每次测试运行拉起的是空库一次性实例，测试结束即回收；常驻演示实例的数据在 `artifacts/demo_sut.db`（重置：停掉控制台后删除 `artifacts/` 与 `data/testflow.db`）。

---

## 6. 接入你自己的被测系统

TestFlow 的调度、隔离、结果模型、报告与控制台是通用的；四个内置开箱套件针对示例系统 TaskFlow，另有一个接入真实系统的范例套件 `erp`（只读）。接入真实项目有两种粒度：

### 6.1 只换被测地址，复用现有页面健康检查

```powershell
$env:TESTFLOW_BASE_URL = "http://127.0.0.1:9000"
.\.venv\Scripts\python.exe -X utf8 -m testflow run all
```

- 复用内置四类套件指向外部系统时，外部系统需提供 `GET /health` 返回 200（runner 用它做就绪/存活检查）。真实系统套件（如 `erp`）走独立的 `external` 分支：不要求 `/health`，用 `GET /` 的可达性检查，且不进行压测。
- 接口/UI 套件断言的是 TaskFlow 的契约与界面，因此要让它们通过，外部系统需与示例语义一致；否则应替换为下面的自定义套件。

### 6.2 编写并挂载自己的套件

1. 在 `suites/unit`、`suites/api`、`suites/ui` 下放 pytest 文件；接口/UI 测试用根 `conftest.py` 的 `sut_url` 或 `api_client`（它们自动使用 `TESTFLOW_BASE_URL` 或自启示例系统）。`testflow run unit|api|ui` 会运行对应目录的 `pytest`。
2. 顶层 `conftest.py` 会读取每个测试函数（或类）的**首行中文 docstring** 作为报告显示标题；参数化用例自动追加 ` · <参数 id>`。没有 docstring 则显示函数名。
3. 性能：直接编辑 `suites/performance/scenarios.yaml` 或替换为你的场景；它通过 `TESTFLOW_BASE_URL` 指向外部系统。
4. 如需注册新套件，在 `testflow/suites.py` 的 `SUITES` 中登记入口路径和执行要求。CLI 和 `POST /api/runs` 支持已登记的套件。常规页面展示 `SUITE_KEYS` 中的套件。
5. UI 测试请统一通过 `app_page` / 浏览器 fixture 获取页面，并使用 Playwright 自动等待；测试失败会自动留存截图。

控制台的「被测系统」页面可以为每个目标系统生成一份接入骨架。点击系统卡片上的「生成接入模板」后，平台会在 `suites/generated/<系统 ID>/` 创建 API、UI 和性能三个示例目录，并自动把该目录绑定到系统配置。生成的 API 与 UI 示例可以直接对目标地址执行，性能场景提供健康检查读取基线。重复生成不会覆盖已有文件，适合在模板上继续添加业务用例。

当前"套件注册表"是代码内的静态字典（非插件发现机制），适合先把流程跑通；要做成企业级多项目/多租户平台，见「已知边界与后续路线」。`suites/erp` 可当作“真实外部系统只读套件”的模板：自有 fixture、不依赖 TaskFlow、不写入项目级凭据。

---

## 7. 数据、产物与报告

```text
data/
  testflow.db                       SQLite：runs（每次运行）、cases（每个用例/检查点）
artifacts/
  runs/<run_id>/                   本次运行的全部产物
    junit.xml                      pytest 的 JUnit XML（单元/接口/UI/ERP）
    pytest.log                     pytest 原始输出（含失败 traceback 摘要）
    perf_result.json               性能测试原始指标、场景、阈值与检查项
    sut.log / sut.db               本次运行独立示例系统日志与数据库（接口/UI/性能）
    screenshots/*.png              UI 用例关键截图与失败截图（含 ERP 登录页 / 用户管理页）
    error.log / report_error.log   运行级异常 / 报告生成异常（如有）
    tmp/                           浏览器等子进程使用的本次运行临时目录
  reports/<run_id>.html            自包含可离线打开的 HTML 报告
  standalone/                      直接 `pytest suites/...` 自测时自启的示例系统
  demo_sut.db / demo_sut.log       控制台托管的常驻示例系统数据与日志
```

- 运行详情页展示用例列表（中文标题、状态、耗时、失败消息）、性能图表、产物文件与 `pytest.log`（或 `error.log`）末尾摘录；报告更完整，包含汇总、详情与性能图表。
- 报告与详情页互相链接；报告文件不依赖控制台 CSS/JS，可单独归档、邮件或作为 CI artifact 上传。
- ERP 只读运行同样生成 JUnit XML、pytest 日志、截图与自包含报告。其页面截图可能包含目标系统的用户列表等页面数据；`artifacts/` 默认被 Git 忽略，外发或上传前请按组织的数据管理要求处理。
- 若运行中途进程被杀，下次启动控制台会将遗留的 `queued/running` 记录标记为 `error`（`mark_interrupted`）并写入原因。
- 清空历史：停止 `testflow serve` 后删除 `data/`（保留 `.gitkeep` 可选）与 `artifacts/` 即可；下次运行会重新初始化。`.gitignore` 已排除这些运行数据与 `.venv`、`_scratch`。

---

## 8. 项目结构

```text
.
├─ testflow/                       平台代码
│  ├─ __init__.py / __main__.py    版本号；python -m testflow 入口
│  ├─ cli.py                       serve / run / list / doctor
│  ├─ config.py                    路径、端口、时区、超时、ERP_* 安全配置（环境变量可覆盖）
│  ├─ suites.py                    套件注册表：四类内置 + external=True 的 ERP 只读套件
│  ├─ runner.py                    执行调度、DemoServer 隔离实例、pytest/性能执行、报告落盘
│  ├─ perf.py                      YAML 场景解析、异步压测引擎、统计分位与检查点
│  ├─ db.py                        SQLite Store：运行/用例、统计、中断恢复
│  ├─ junit.py                     JUnit XML 解析与结果汇总（含中文标题）
│  ├─ reporting.py / charts.py     日志/时长过滤器、独立报告渲染、SVG 折线图
│  ├─ demo_manager.py              控制台托管的常驻示例系统进程管理
│  ├─ utils.py                     时间、ID、路径、产物列表等工具
│  └─ web/
│     ├─ app.py                    FastAPI 控制台：页面路由 + JSON API + 静态资源
│     ├─ templates/*.html          base / index / suites / runs / run_detail / report / 404
│     └─ static/                   console.css / console.js / report.css
├─ demo_sut/                       示例被测系统 TaskFlow
│  ├─ app.py                       FastAPI 路由与校验
│  ├─ rules.py                     业务规则纯函数（单元测试对象）
│  ├─ store.py                     SQLite 任务存取与种子数据
│  ├─ __main__.py                  uvicorn 启动入口（--port / --db / --seed / --no-seed）
│  └─ static/                      index.html / app.js / style.css
├─ suites/                         测试代码与场景
│  ├─ unit/test_rules.py
│  ├─ api/                         test_health_and_list.py / test_task_crud.py / test_validation.py
│  ├─ ui/                          conftest.py / test_taskflow_ui.py
│  ├─ performance/scenarios.yaml
│  └─ erp/                         conftest.py / test_api_readonly.py / test_ui_readonly.py（真实 ERP 只读）
├─ tests/                          平台自测（40 条，约 8 秒）
│  ├─ conftest.py                  isolated_config：把数据/产物重定向到临时目录
│  ├─ test_core.py                 Store、JUnit 解析、图表、性能统计/场景解析、报告
│  ├─ test_perf_engine.py          启动临时 TaskFlow 真跑最小性能场景
│  ├─ test_runner.py               真跑 unit 套件、后台线程、busy/异常分支
│  ├─ test_web_app.py              控制台页面、运行 API、详情/报告/产物与安全边界
│  └─ test_erp_integration.py      ERP 注册表 / 仅 all 排除 / 缺参快速失败 / 卡片呈现与凭据不回显
├─ conftest.py                     根 fixtures：sut_url / api_client / task_factory / 中文标题 hook
├─ scripts/                        setup.bat / start.bat / test-all.bat / check_env.py（换机自动修复与依赖自检）
├─ docs/                           erp-target-notes.md（ERP 接入说明）+ screenshots/（界面截图）
├─ pyproject.toml / requirements.txt
└─ README.md
```

---

## 9. 开发与自测

```powershell
# 平台自测（不会触碰正式的 data/ 与 artifacts/，全部使用临时目录/独立数据库）
.\.venv\Scripts\python.exe -X utf8 -m pytest -q
# 带覆盖率
.\.venv\Scripts\python.exe -X utf8 -m pytest -q --cov=testflow --cov-report=term-missing:skip-covered
# 只跑某个示例套件（直接 pytest 时会自启隔离的示例系统）
.\.venv\Scripts\python.exe -X utf8 -m pytest suites/api -q
.\.venv\Scripts\python.exe -X utf8 -m pytest suites/unit -q
# 注意：直接 pytest suites/ui 时，Playwright 需要可用的 TEMP/TMP（见常见问题）

# ERP 外部系统示例（按需运行，会登录真实系统并查询数据）
.\.venv\Scripts\python.exe -X utf8 -m testflow run erp --account-id <账号ID>
```

- 平台自测覆盖 SQLite、JUnit、图表、性能引擎、运行器、报告安全和 Web API。当前 **43 条平台自测不会访问真实 ERP**。
- 注意 `tests/` 使用 pytest 的 `--junitxml` 解析、`TestClient` 等会引入依赖库的弃用警告（如 starlette 提示 `httpx2`），不会导致失败，也不影响业务套件。
- 修改代码后的基本检查：`python -m compileall -q testflow demo_sut suites tests`，`python -m testflow doctor`，再跑平台自测。

### GitHub 双人协作

主分支保持可运行。每个人从最新的 `main` 创建自己的功能分支，完成后运行平台自测和相关套件，再推送分支并通过 Pull Request 合并。

```powershell
git switch main
git pull
git switch -c feature/简短功能名
# 修改代码并运行相关测试
git add -A
git commit -m "简要说明修改"
git push -u origin feature/简短功能名
```

合并请求通过后，回到本地 `main` 执行 `git pull`。`.venv`、本地数据库、运行报告和测试产物已排除在 Git 之外；不要提交 `.env` 或密码。ERP 测试账号密码保存在本机 SQLite 中，账号配置应在另一位开发者的环境单独添加。

---

## 10. 验证结果（2026-12-26，本机）

| 项目 | 结果 |
| --- | --- |
| 平台自测 `pytest tests -q` | **40 passed**（8.20 秒） |
| 单元测试（Web 触发） | **51 / 51 passed**，0.74 秒 · `R20261226-185956-c1b3` |
| 接口测试（Web 触发） | **41 / 41 passed**，3.65 秒 · `R20261226-185956-9268` |
| UI 自动化测试（Web 触发） | **8 / 8 passed**，8.22 秒，系统 Edge 无头实测 · `R20261226-185956-2a8d` |
| 性能测试（Web 触发） | **2 个场景 / 9 个检查点全部通过**，19.70 秒 · `R20261226-185956-fefc`；`task-list-read` 532.2 RPS、P95 97.5 ms；`task-write-mix` 198.0 RPS、P95 60.6 ms |
| ERP 只读测试（Web 触发） | **19 / 19 passed**（13 接口 + 6 浏览器），8.25 秒 · `R20261226-190029-8650`，目标 `http://172.18.20.158`，只读巡检 |
| 最终干净历史 Web 验收 | 从空数据库开始：点击「全部运行」→ 四类内置 109 / 109 通过且只生成 4 条记录；再点击「运行 ERP 只读测试」→ 19 / 19 通过。最终 5 条运行 / 128 个用例与检查点全部通过；桌面 1440px 与移动 390px 无横向溢出；所有页面、独立报告零控制台错误与零失败资源请求 |
| **换机可移植性实测**（独立目录 + 隔离 venv，旧 `.venv` 故意指向不存在的 Python） | `scripts\start.bat` 自动重建虚拟环境并从镜像安装全部依赖（含 `tzdata`），自检发现 Edge 后成功启动 help；`scripts\test-all.bat`：**40 条平台自测 passed（5.92s）→ 四类内置 109 / 109 通过（29.4s）**，退出码 0 |

![TestFlow 性能测试独立报告（自包含 HTML）](docs/screenshots/perf-report.png)

![ERP 只读测试独立报告（自包含 HTML）](docs/screenshots/erp-report.png)

> 性能数字来自本机单次运行（Windows + 本地回环 + 内置轻量 FastAPI 服务），仅用于展示统计口径与量级；CPU 负载、磁盘、杀毒软件都会影响结果，不代表任何 SLA 承诺。阈值的目的是演示"可判定、可追溯"，请按你的环境基线调整。
>
> 说明：上表「性能测试（Web 触发）」及对应截图产生于 19:00，当时默认阈值更严格（读 P95 ≤ 250ms / P99 ≤ 500ms）；之后为降低换机后的误报把默认阈值调整为 4.3 节的“可移植演示基线”。历史运行的阈值保存在其自身的 JUnit/报告/指标 JSON 中，不会被改写；新运行使用新阈值。

---

## 11. 已知边界与后续路线

**当前边界（诚实说明）**

- 单机单进程：同一时间仅一个运行在执行；任务队列是内存中的单个后台线程（无持久化队列、无分布式 worker）。若进程在运行中退出，下次启动会把该运行标记为中断错误，不会自动续跑。
- 存储为本地 SQLite + 文件系统产物，无对象存储、无历史数据归档与清理策略（需手动清理 `artifacts/`、`data/`）。
- 无用户体系、权限、审计日志与 API 鉴权；默认只绑定 `127.0.0.1`。若需对外提供服务，必须在前面加反向代理鉴权并改用 `--host 0.0.0.0`。
- UI 测试基于 Playwright Chromium；内置示例针对 TaskFlow 页面，真实系统目前只有 ERP 的桌面 Web 只读巡检。不支持移动原生 App、桌面客户端或跨浏览器矩阵（Firefox/WebKit 未接入）；ERP 未做 390px 移动端兼容性断言，也未覆盖 ERP App 端。
- 性能引擎是单机 HTTP 闭环压测（asyncio + httpx），不是分布式压测平台；暂无 WebSocket、gRPC、浏览器端性能（Core Web Vitals）采集；没有长时间稳定性/浸泡模型与基线自动对比。
- 复用四类内置套件指向外部系统时，要求 `GET /health` 返回 200；真实系统套件（external）不依赖该约定，用自己的可达性/登录检查。可用的专用真实系统套件目前只有 ERP 只读回归。
- ERP 套件“只读”指不改业务数据：仅登录换取令牌并查询，不新增/修改/删除/重置密码，也不做压测或稳定性测试。登录本身可能产生服务端会话与安全审计记录；覆盖范围是登录、当前管理员权限范围内的菜单/角色/用户/部门/公开配置查询与登录页巡检，不是 ERP 全量业务验收，也不替代安全测试。
- 测试账号密码可通过 Windows DPAPI 加密保存在本机 SQLite，密文仅能由当前 Windows 用户解密；尚未接入集中密钥库或凭据轮换。外部系统截图与报告可能包含页面数据，保存在本地 `artifacts/`（已 gitignore），对外分享前需按数据管理要求处理。
- 报告与屏幕展示为简体中文；日期时间展示使用 `TESTFLOW_TZ`（默认 Asia/Shanghai）。
- CI 工作流文件 `.github/workflows/ci.yml` 为 Linux 上的参考配置，未在本机（Windows）执行远端验证。

**后续可演进方向**

1. 测试管理与插件化：YAML/数据库驱动的用例仓库、用例标签与优先级、按标签选择执行、套件插件注册。
2. 并行与分布式：多 worker 执行、队列持久化、性能节点横向扩展、运行取消与超时回收。
3. 质量门禁与趋势：基于历史基线的性能回归对比、通过率趋势告警、Webhook/邮件通知、JUnit 与 HTML 报告上传到 CI。
4. 企业能力：登录鉴权、RBAC、项目/环境隔离、审计、对象存储与保留策略、Docker 化部署。
5. 更丰富的测试类型：契约测试、安全扫描、兼容性矩阵、移动端 UI、压力/稳定性/尖峰模型；`suites/erp` 扩展采购/销售/库存等经授权的只读业务链路、按角色权限矩阵回归，并在独立测试环境补写入类端到端用例。

---

## 12. 常见问题

**Q1：启动时报端口被占用？**
控制台默认 `8600`、常驻示例系统 `8601`；先结束占用进程，或 `python -m testflow serve --port 8610` 并设置 `TESTFLOW_DEMO_PORT=8611`。每次测试运行使用的临时实例端口自动挑空闲端口，不用手工管。

**Q2：UI 测试报无法启动浏览器 / 找不到 Chromium？**
安装 Microsoft Edge 或 Google Chrome；或执行 `.\.venv\Scripts\python.exe -m playwright install chromium` 安装 Playwright 自带浏览器（套件默认依次尝试 `msedge`、`chrome`、自带 Chromium）。也可用 `TESTFLOW_BROWSER_CHANNEL=msedge` 显式指定，用 `TESTFLOW_HEADED=1` 观察界面。

**Q3：直接跑 `pytest suites/ui` 时 Playwright 报 `EPERM ... mkdtemp`？**
部分 Windows 环境对系统临时目录有权限限制。通过 `testflow run ui` / Web 触发时，runner 已把 `TEMP/TMP/TMPDIR` 指向运行目录下的 `tmp/`，无需处理；直接 pytest 时请在可写的 `TEMP` 下运行，例如 PowerShell：`$env:TEMP="$PWD\artifacts\tmp"; $env:TMP=$env:TEMP`。

**Q4：`pip install` 很慢或超时？**
使用清华镜像：`.\.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple --trusted-host pypi.tuna.tsinghua.edu.cn`。本机 `.venv` 创建时带了 `--system-site-packages`；新机器用普通 `python -m venv .venv` 即可。

**Q5：需要清空演示数据/历史记录？**
停止服务后删除 `data/testflow.db` 与 `artifacts/runs`、`artifacts/reports`（或整个 `data/`、`artifacts/`），下次启动自动重建；控制台下次启动重新生成示例系统种子数据。

**Q6：如何只验证平台自身不依赖浏览器？**
`.\.venv\Scripts\python.exe -X utf8 -m pytest tests -q` 40 条平台自测全部使用临时数据库和临时服务器，不会启动浏览器，也不会访问真实 ERP 或改动正式数据（ERP 接入测试仅验证注册、快速失败、页面与密钥不回显）。

**Q7：测试账号如何提供密码？**
在「测试账号」页面保存密码时，TestFlow 使用 Windows DPAPI 加密后写入本机数据库。也可以留空密码并设置备用环境变量。CI 或其他 Windows 用户下运行时，建议使用受保护的 CI Secret。不要把密码写入批处理文件、README 或测试代码。

**Q8：为什么点「全部运行」不会跑 ERP？**
`all` 运行单元、接口、UI 和性能四类套件。ERP 接入示例可用 `testflow run erp` 单独运行。

---

*TestFlow 0.1.0 — 轻量级自动化测试平台：让测试成为可重复、可追溯、可展示的工程能力。*
