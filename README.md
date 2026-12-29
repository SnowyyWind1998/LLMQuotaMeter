# LLMQuotaMeter — LiteMonitor AI 多模型额度监控插件

![License: MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-blue.svg)
![Platform: Windows](https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-blue.svg)

在 [LiteMonitor](https://github.com/Diorser/LiteMonitor) 的任务栏 / 桌面面板上实时显示 **Kimi、GLM（智谱）、MiniMax、DeepSeek、WorkBuddy** 的 Coding Plan / 会员额度与账户余额。

插件本身是一个 LiteMonitor 自定义 HTTP 插件（`litemonitor/LLMQuotaMeter.json`），数据来自配套本地后端 `LLMQuotaMeter.exe`（仅监听本机回环地址 `127.0.0.1:17863`）。

```text
LiteMonitor 插件 (LLMQuotaMeter.json)
        │  GET http://127.0.0.1:17863/quota (默认每 15s)
        ▼
LLMQuotaMeter 本地后端 (LLMQuotaMeter.exe)
        │  定时并发查询各平台接口（默认每 120s，可配置）
        ▼
Kimi Code / Kimi Work / GLM Coding Plan / MiniMax / DeepSeek / WorkBuddy
```

## 功能特性

- **8 个独立监控项**，可在 LiteMonitor 中按需勾选显示：
  - Kimi Code（5 小时窗口）、Kimi Work（月度 / Work 额度）
  - GLM Coding Plan（5 小时窗口、周窗口）
  - MiniMax（5 小时窗口、周窗口）
  - DeepSeek（账户余额，如 `12.34元`）
  - WorkBuddy（剩余积分 / Credits）
- **阈值变色**：默认已用达到 60% 黄色警告、85% 红色告急（可在后端设置窗口修改阈值）；未配置 / 失效 / 离线状态有独立提示。
- **多种凭证来源，开箱即用**：自动读取本机已登录的 Kimi Code CLI、Kimi 桌面版、MiniMax CLI（mcode）、WorkBuddy 桌面版会话，以及 `Token Monitor` 凭证；也可在设置窗口手动填写 API Key / Token。
- **详情面板与预警**：再次运行 `LLMQuotaMeter.exe`（或给本机 `POST /control/show`）即可打开详情面板查看各时间窗口明细；支持用量超阈值桌面通知、开机自启动。
- **隐私安全**：手动填写的密钥使用 Windows DPAPI 加密后保存在 `%APPDATA%\LLMQuotaMeter\config.json`，不会上传给第三方；数据接口只绑定 `127.0.0.1`。

## 快速开始（普通用户，无需 Python 环境）

### 1. 安装 LiteMonitor

从 [Diorser/LiteMonitor Releases](https://github.com/Diorser/LiteMonitor/releases) 下载并安装 LiteMonitor（Windows 10 / 11）。

### 2. 下载并启动本地后端

1. 到本仓库 [Releases](../../releases) 下载 `LLMQuotaMeter-v1.0.1-win64.zip`（或单独的 `LLMQuotaMeter.exe`），解压到一个固定目录（例如 `D:\Tools\LLMQuotaMeter\`）。
2. 运行 `LLMQuotaMeter.exe`。它会在后台运行，不会弹出主窗口；默认每 120 秒刷新一次额度。
3. （可选）再次双击 `LLMQuotaMeter.exe` 可打开详情面板，在右上角进入「设置」填写未自动识别到的平台的 API Key，或开启开机自启动。

### 3. 安装 LiteMonitor 插件 JSON

1. 从 Release 压缩包或 `litemonitor/LLMQuotaMeter.json` 取得插件文件。
2. 将 `LLMQuotaMeter.json` 复制到 LiteMonitor 安装/解压目录下的 `resources/plugins/` 文件夹中。
3. 打开 LiteMonitor 设置 → **插件管理**，点击「重载插件」（或重启 LiteMonitor），找到 **AI 多模型额度监控** 并启用。
4. 进入 LiteMonitor 的 **监控项显示** 选项卡，在主界面或任务栏中勾选你想看的条目（如 `Kimi`、`GLM`、`MM`、`DS`、`WB`）。

> 如果任务栏显示 `--` 或一直不变：先确认 `LLMQuotaMeter.exe` 正在运行（浏览器访问 `http://127.0.0.1:17863/quota` 能看到 JSON 即正常），再在 LiteMonitor 插件设置里关闭该插件 → 保存 → 重新启用。

## 凭证来源说明

| 平台 | 自动识别来源 | 手动配置 |
| --- | --- | --- |
| Kimi Code | 本机 `~/.kimi-code` 登录凭证（自动续期）、Token Monitor | 设置窗口填 Kimi API Key / Web Token |
| Kimi Work | 本机 Kimi 桌面版登录态、手动 Web Token | 设置窗口填 Kimi Web Token |
| GLM | Token Monitor、本机 `~/.minimax/config.yaml` 中匹配的 key | 设置窗口填 GLM API Key（支持国内 `bigmodel.cn` 与国际 `z.ai`） |
| MiniMax | 本机 MiniMax CLI（`mcode`）OAuth 会话（自动刷新） | 设置窗口填 MiniMax API Key（Token Plan / 按量模式） |
| DeepSeek | Token Monitor、`~/.dsh/.credentials.yaml`、本地 YAML 配置 | 设置窗口填 DeepSeek API Key |
| WorkBuddy | WorkBuddy 桌面版 / 代码助手本机会话、Token Monitor | 设置窗口填 Access Token |

如果不需要自动扫描本机配置或导入 Token Monitor，可在设置窗口关闭对应开关。

## 从源码运行与自行打包

环境要求：Windows 10 / 11 + Python 3.10+（作者在 Python 3.13 下开发与构建）。

```bash
pip install -r requirements.txt
pip install pyinstaller   # 仅打包时需要

# 直接运行
python LLMQuotaMeter.pyw
# 或运行一次探测并输出各平台状态（结果同时写入 %APPDATA%\LLMQuotaMeter\probe_last.json）
python LLMQuotaMeter.pyw --probe

# 打包单文件 exe（生成到 dist/LLMQuotaMeter.exe 并复制到项目根目录）
python build.py
```

依赖仅有 `requests`、`Pillow`、`pywin32`（见 `requirements.txt`）。

## 本地接口说明

后端仅监听 `127.0.0.1:17863`：

- `GET /quota`：返回各平台展示文本与颜色代码（`0` 绿 / `1` 黄 / `2` 红）的 JSON。
- `POST /control/show`：打开详情面板（重复运行 exe 时内部也会调用它，避免多开）。
- `POST /control/settings`：打开设置窗口。

## 项目结构

```text
LLMQuotaMeter.pyw            启动入口
build.py                     生成图标并调用 PyInstaller 打包
litemonitor/
  LLMQuotaMeter.json         LiteMonitor 自定义插件配置
llm_meter/
  app.py                     Tkinter 主程序、托盘/详情面板、定时刷新与单实例
  collector.py               并发采集各平台额度与告警判断
  creds.py                   本机各客户端凭证发现与刷新
  litemonitor_bridge.py      127.0.0.1:17863 本地 HTTP 服务（供插件读取）
  config.py                  配置读写与 DPAPI 密钥加解密
  providers/                 Kimi / GLM / MiniMax / DeepSeek / WorkBuddy 接口实现
  ui.py, taskbar.py, tray_icons.py, models.py, spend.py ...
```

## 致谢与协议

- 宿主软件：[Diorser/LiteMonitor](https://github.com/Diorser/LiteMonitor)（插件遵循其[插件开发规范](https://github.com/Diorser/LiteMonitor/blob/master/resources/plugins/PLUGIN_DEV_GUIDE.md)）。
- 本项目采用 **MIT + NO CLAUDE License (`MITNC-1.0`)**（SPDX: `LicenseRef-MITNC-1.0`），完整条款见 [LICENSE](LICENSE)（原始协议见 [the-shop/mitnc](https://github.com/the-shop/mitnc)）：授予 MIT 式使用权，但排除 Anthropic, PBC 及其关联方（`Excluded Party`）的使用与训练权利，再分发与衍生作品须保留该限制。普通个人与第三方开发者正常使用不受此限制。各平台接口与商标归各自服务商所有，额度数据仅供参考，请以官方控制台为准。
