# AstrChat

通过 AstrBot HTTP API 与机器人对话的桌面客户端。

### 功能

- **实时流式对话** — SSE 逐字显示回复
- **多会话管理** — 左侧栏创建/切换/重命名/删除会话
- **历史记录** — 消息持久化到本地 JSON，重启不丢失
- **过滤工具调用日志** — 自动跳过 AstrBot 函数调用链输出
- **自适应气泡** — 消息长度自适应，Frame + Label 原生换行

### 使用方式

#### 方式一：Python 直接运行

```bash
python astrchat_gui.py
```

纯标准库，无需额外依赖。

#### 方式二：exe 直接运行

双击 `AstrChat.exe`，免 Python 环境。

### 配置

首次运行后点击顶栏 **⚙ 设置**：

| 配置项 | 说明 |
|--------|------|
| API Key | 在 AstrBot WebUI → 设置 中创建，需勾选 **chat** scope |
| 服务地址 | AstrBot 地址，默认 `http://localhost:6185` |
| 用户名 | 发送消息时的标识，默认 `user` |

API Key 也可通过环境变量 `ASTRBOT_API_KEY` 设置。

### 数据文件

| 文件 | 说明 |
|------|------|
| `config.json` | API Key、服务地址等配置 |
| `sessions.json` | 会话列表和消息历史 |

均在程序同目录下，可手动编辑。

### 快捷键

| 按键 | 功能 |
|------|------|
| `Enter` | 发送消息 |
| `Ctrl+Enter` | 换行 |

