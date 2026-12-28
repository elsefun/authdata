# AuthData

AuthData 是一个本地运行的智能数据处理工作台。它可以合并多份 CSV / Excel 文件，通过 HDFS 与 ODS / DWD / DWS / ADS 四层数据处理生成数据集画像和交互图表，并提供带记忆、用户画像和业务规则的对话助手。

## 主要功能

- **数据接入**：上传 CSV / TSV / Excel，多份同结构文件按列名并集合并。
- **数据处理流水线**：上传 HDFS，依次完成 ODS、DWD、DWS、ADS 四层加工。
- **数据洞察**：KPI 指标卡与按领域生成的 ECharts 图表。
- **智能助手**：基于 LangGraph 的助理判断、记忆召回、事件召回、规则召回和工具调用。
- **长期个性化**：服务端会话历史、长期记忆、用户画像、话题状态、任务单与业务规则。

## 环境要求

| 项目 | 要求 |
| --- | --- |
| 操作系统 | Windows 10/11 x64（当前验证环境；桌面窗口和 WSL 数仓流水线均为 Windows 方案） |
| Python | 3.12（当前验证版本为 3.12.6） |
| 浏览器 | Edge / Chrome 等现代浏览器 |
| 桌面窗口 | pywebview + Microsoft Edge WebView2 Runtime（Windows 11 和较新的 Windows 10 通常已自带） |
| 大数据环境 | WSL2 + Ubuntu-22.04 + JDK 8 + Hadoop + Hive + Spark；可选 ZooKeeper / HBase / Kafka / Flume |
| 网络 | 安装 Python 依赖、下载向量模型、调用 DeepSeek API 时需要；离线使用时需要提前准备缓存 |

当前只在 Windows 11 上验证过完整流程；Linux / macOS 未验证，且 `app/desktop.py` 与 `app/dataflow/wsl.py` 依赖 Windows API / WSL，不属于跨平台支持范围。

不需要 Node.js：前端是静态页面，ECharts 脚本已经放在 `app/static/echarts.min.js`。不需要单独的数据库服务，会话、记忆、画像等使用 `data/` 下的本地 JSON / JSONL 文件。

## 快速开始（Python 部分）

### 1. 创建虚拟环境

在项目根目录执行（PowerShell）：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

如果 PowerShell 不允许激活脚本，可以不激活，直接使用：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. 安装依赖

```powershell
python -m pip install -r requirements.txt
```

`requirements.txt` 已按开发环境锁定主要版本，包含四组依赖：

- **Web 服务**：`fastapi`、`uvicorn`、`python-multipart`、`pydantic`
- **智能体**：`langchain`、`langchain-core`、`langchain-openai`、`langgraph`
- **长期记忆向量模型**：`sentence-transformers`、`transformers`、`torch`、`numpy`
- **Excel 与桌面窗口**：`openpyxl`、`pywebview`

`python-multipart` 是 FastAPI 接收上传文件表单所必需的。`pywebview` 只用于桌面窗口；只跑浏览器模式时不需要它。

### 3. 配置模型密钥

`app/agent/llm.py` 从**进程环境变量**读取配置，项目不会自动加载 `.env` 文件。当前 PowerShell 窗口里设置后启动：

```powershell
$env:DEEPSEEK_API_KEY = "<你的 DeepSeek API Key>"
# 可选，不设置则使用默认值
$env:DEEPSEEK_MODEL = "deepseek-chat"
$env:DEEPSEEK_BASE_URL = "https://api.deepseek.com"
```

也可以把变量设置为 Windows 用户环境变量后重新打开终端。不要把真实 Key 写进代码、README 或任何准备 `git add` 的文件。

不配置 Key 时，网页界面和已有的数据接口仍可使用，但 `/api/chat`、`/api/chat/stream` 会返回“没有配置 DEEPSEEK_API_KEY”的提示。

### 4. 启动

**浏览器模式（不需要 pywebview 也能跑 Web 部分）：**

```powershell
python app\main.py
```

浏览器打开 <http://127.0.0.1:8770/>。端口可通过环境变量 `AUTHDATA_UI_PORT` 修改。

**桌面窗口模式（Windows）：**

```powershell
python app\desktop.py
```

它会启动同一个本地服务，再用 pywebview 打开原生窗口。仓库根目录的 `start_ui.bat` 也是桌面模式，但里面写死了本机路径 `F:\deep learning__venv\venv\Scripts\pythonw.exe`，换机器后请改成自己的虚拟环境路径。

## 大数据环境配置（WSL2）

只有在需要“上传 → HDFS → ODS / DWD / DWS / ADS 四层处理 → 出图”时才需要这一整套环境。只启动浏览器界面不需要先部署 WSL。

### 1. 系统与路径约定

- 项目默认按 **WSL 发行版 `Ubuntu-22.04`** 调用 `wsl.exe`；代码里的发行版名在 `app/dataflow/wsl.py` 的 `WSL_DISTRO`，如果实际名称不同需要同时修改这里。
- WSL 中需要启用 systemd（部署脚本会管理 SSH、MySQL 等服务），并建议分配至少 8GB 内存给完整大数据栈。
- `app/dataflow/cluster.py` 的默认脚本路径假设项目位于 `F:\deep learning__venv\AuthData`，对应 WSL 的 `/mnt/f/deep learning__venv/AuthData`。项目换了目录时，要在 `data/cluster.json` 里写自己的 WSL 路径。

### 2. 在 WSL 中部署组件

以下命令在 WSL Ubuntu 终端中执行，脚本目录对应 Windows 项目的 `deploy/wsl/`：

```bash
cd "/mnt/f/deep learning__venv/AuthData/deploy/wsl"

# 1) 下载安装包：不要 sudo，可断点续传
bash 00_download.sh

# 2) 按顺序执行基础安装脚本（需 sudo）
sudo bash 01_base.sh       # JDK 8、MySQL、SSH 免密、目录与环境变量
sudo bash 02_hadoop.sh     # Hadoop 3.3.6 伪分布式：HDFS + YARN
sudo bash 04_hive.sh       # Hive 3.1.3 Metastore（运行前设置 HIVE_DB_PASSWORD）
sudo bash 05_spark.sh      # Spark 3.5.10
```

`04_hive.sh` 的 MySQL 密码不再写死在仓库里，首次部署前要设置环境变量并随 `sudo` 传入：

```bash
sudo HIVE_DB_PASSWORD='<自己设置的 Metastore 密码>' bash 04_hive.sh
```

密码只允许字母、数字和 `_ @ . -`。`HIVE_DB_USER` 可选，默认 `hive`。这个密码只用于本机 WSL 中的 Hive Metastore 数据库，不需要和 WSL 登录密码相同。

可选扩展组件（AuthData 的核心四层处理不依赖它们）：

```bash
sudo bash 03_zookeeper.sh   # 为 HBase 提供 ZooKeeper
sudo bash 06_hbase.sh       # HBase 2.6.7
sudo bash 07_kafka_flume.sh # Kafka 3.9.1 + Flume 1.11.0
```

脚本下载的组件版本与镜像地址统一在 `deploy/wsl/versions.env` 中；当前清单包括 Hadoop 3.3.6、Hive 3.1.3、Spark 3.5.10、HBase 2.6.7、ZooKeeper 3.8.8、Kafka 3.9.1、Flume 1.11.0 和 MySQL Connector 8.0.33。

启停与检查：

```bash
sudo bash stack.sh start core   # HDFS + YARN + JobHistory
sudo bash stack.sh start hive   # MySQL + Hive Metastore + HiveServer2
sudo bash stack.sh start spark  # 可选
sudo bash stack.sh status
```

### 3. 配置集群密码文件

在 Windows 项目的 `data/` 下新建 `data/cluster.json`（该文件已被 `.gitignore` 排除，**不要提交**）。示例：

```json
{
  "sudo_password": "<你的 WSL 用户 sudo 密码>",
  "stack_script": "/mnt/f/deep learning__venv/AuthData/deploy/wsl/stack.sh",
  "metastore_script": "/mnt/f/deep learning__venv/AuthData/deploy/wsl/start_metastore.sh",
  "keep_warm": false
}
```

- `sudo_password`：Windows 侧调用 `wsl.exe` 拉起 HDFS / Hive 时使用，必须是 WSL 中该用户的 sudo 密码。
- `stack_script` / `metastore_script`：WSL 内路径，不是 `F:\...` 这种 Windows 路径；项目移动后要同步改。
- `keep_warm`：应用退出时是否让大数据服务继续运行；默认 `false`。
- 如果缺少这个文件，`cluster.ensure_ready()` 会尝试用空密码启动并失败；请在本机自行创建，不要从别人那里复制密码。

## 长期记忆的向量模型

`app/agent/recall.py` 使用 `BAAI/bge-small-zh-v1.5` 给长期记忆做向量召回，且代码强制离线加载：

```python
MODEL_CACHE = Path(__file__).resolve().parents[3] / "Ocean_chat" / "huggingface_cache"
```

对于 `AuthData` 位于 `F:\deep learning__venv\AuthData` 的情况，模型缓存目录是：

```text
F:\deep learning__venv\Ocean_chat\huggingface_cache
```

模型权重没有提交到仓库。换机器后需要二选一：

1. 下载模型到上述缓存目录：
   ```powershell
   python -c "from huggingface_hub import snapshot_download; snapshot_download('BAAI/bge-small-zh-v1.5', cache_dir=r'F:\deep learning__venv\Ocean_chat\huggingface_cache')"
   ```
   如果项目不在这个父目录下，把 `cache_dir` 换成“AuthData 的上一级目录 / `Ocean_chat/huggingface_cache`”，或者修改 `app/agent/recall.py` 的 `MODEL_CACHE`。
2. 不配置模型：应用仍能启动，其他功能正常，但长期记忆召回会记录一条预热/编码失败日志并返回空内容。

显存不是必需条件：向量编码固定使用 `device="cpu"`。

## 目录结构

```text
AuthData/
├─ app/
│  ├─ main.py             # FastAPI 本地服务与接口
│  ├─ desktop.py          # pywebview 桌面窗口入口
│  ├─ agent/              # 智能体：LangGraph、提示词、记忆、画像、召回与工具
│  ├─ dataflow/           # 数据接入、四层处理、图表、集群管理
│  └─ static/             # 前端页面（HTML / CSS / JS / ECharts）
├─ assets/                # 图标
├─ deploy/wsl/            # WSL 大数据组件部署脚本
├─ requirements.txt       # Python 依赖及验证版本
├─ start_ui.bat           # Windows 桌面启动脚本（按本机 venv 路径调整）
└─ README.md
```

## 本地数据与安全

以下内容只保存在本机，已被 `.gitignore` 排除，不会进入仓库：

- `data/`：上传文件、清洗结果、会话、事件、记忆、画像、任务单、规则、日志，以及含本机 sudo 密码的 `data/cluster.json`。
- `.webview/`：桌面端 WebView2 用户数据与浏览器缓存。
- `_shots/`：本地截图与测试产物。
- `.env` 等本机密钥文件、`*.pem`、`*.key` 等证书/密钥文件。

仓库中不包含任何真实凭据。`deploy/wsl/04_hive.sh` 的 Hive 数据库密码已改为执行时通过 `HIVE_DB_PASSWORD` 环境变量传入；`DeepSeek` 的 Key 只从 `DEEPSEEK_API_KEY` 环境变量读取。

## 常见问题

- **启动页面正常，但上传数据后处理失败**：先检查 WSL 发行版名、`data/cluster.json` 路径和 sudo 密码，以及 Hadoop / Hive Metastore / Spark 是否在线。
- **能使用界面但聊天报 503**：设置当前进程的 `DEEPSEEK_API_KEY` 后重启应用。
- **日志显示 `[memory] bge 预热失败`**：向量模型缓存缺失；按上一节准备模型，或先接受长期记忆召回关闭。
- **`start_ui.bat` 一闪而过**：里面是原作者的虚拟环境路径；改成自己的 `.venv\Scripts\pythonw.exe`，或直接运行 `python app/desktop.py`。
- **`.xls` 上传失败**：代码当前通过 `openpyxl` 读取的是 `.xlsx`；老式 `.xls` 建议先用 Excel 另存为 `.xlsx` 或 CSV。
