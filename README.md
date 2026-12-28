# AuthData

AuthData 是一个本地运行的智能数据处理工作台。它可以合并多份 CSV / Excel 文件，通过 HDFS 与 ODS / DWD / DWS / ADS 四层数据处理生成数据集画像和交互图表，并提供带记忆、用户画像和业务规则的对话助手。

## 主要功能

- **数据接入**：上传 CSV / TSV / Excel，多份同结构文件按列名并集合并。
- **数据处理流水线**：上传 HDFS，依次完成 ODS、DWD、DWS、ADS 四层加工。
- **数据洞察**：KPI 指标卡与按领域生成的 ECharts 图表。
- **智能助手**：基于 LangGraph 的助理判断、记忆召回、事件召回、规则召回和工具调用。
- **长期个性化**：服务端会话历史、长期记忆、用户画像、话题状态、任务单与业务规则。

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
├─ start_ui.bat           # Windows 桌面启动脚本（按本机 venv 路径调整）
└─ README.md
```

## 本地运行

1. 准备已安装项目依赖的 Python 环境（FastAPI、Uvicorn、pywebview、LangChain、LangGraph、sentence-transformers 等）。
2. 启动本地服务：`python app/main.py`，浏览器访问 <http://127.0.0.1:8770/>；或运行 `python app/desktop.py` 打开桌面窗口。
3. 要使用对话功能，需要在启动前设置环境变量 `DEEPSEEK_API_KEY`。模型默认使用 `deepseek-chat`，可选设置 `DEEPSEEK_MODEL`、`DEEPSEEK_BASE_URL`。
4. 大数据组件部署在 WSL 中，脚本位于 `deploy/wsl/`。执行 `04_hive.sh` 前必须设置 `HIVE_DB_PASSWORD`（Hive Metastore 的 MySQL 密码），不要再把密码写进脚本。

## 本地数据与安全

以下内容仅保存在本机，已被 `.gitignore` 排除，不会进入仓库：

- `data/`：上传数据、处理结果、会话、事件、记忆、画像、任务单、规则、日志，以及含本机密码的集群配置。
- `.webview/`：桌面端 WebView2 用户数据与浏览器缓存。
- `_shots/`：本地截图和测试产物。
- `.env` 等本机密钥文件。

需要集群自动拉起时，在本机自行创建 `data/cluster.json` 并填写自己的密码和脚本路径。仓库中不包含任何真实凭据。

## 说明

- 部署脚本中的集群路径与 Windows 桌面启动脚本使用了本机路径，换机器时请按实际路径调整。
- 初始仓库只提交源码、图标、部署脚本和本说明；运行数据不会上传到 GitHub。
