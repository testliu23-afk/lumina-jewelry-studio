# LUMINA Jewelry Studio 客户交付说明

LUMINA Jewelry Studio 是一个本地部署的珠宝 AI 内容工作台，用于完成珠宝图片生成、视频素材生成、素材管理、社媒文案生成和小红书 / Facebook 发布准备。

本文档面向最终交付客户。按文档操作即可启动、配置和排查常见问题。

## 1. 功能概览

- 珠宝图片生成：上传商品图，生成精修图、细节图、上身图、宣传图。
- 视频素材生成：上传参考图 / 视频 / 音频，生成可发布的视频素材。
- 素材库：保存生成图片、本地上传图片、本地上传视频和生成后的视频。
- 发布中心：选择素材，编辑标题、正文、话题标签，发布或定时发布。
- LLM 文案生成：选择图片或视频后，自动生成更拟人化、更有吸引力的标题、正文和标签。
- 小红书发布：默认通过本地 xiaohongshu-mcp 服务完成自动化发布流程。
- Facebook 发布：支持本地 Facebook MCP，也支持 Meta Graph API。

## 2. 推荐部署方式

Windows 客户端交付推荐使用本地启动方式：

```text
双击 start.bat
```

`start.bat` 会自动尝试启动：

- LUMINA 主服务：`http://127.0.0.1:8787`
- 小红书 MCP：`http://127.0.0.1:18060`
- Facebook MCP：`http://127.0.0.1:18070`

启动后浏览器会自动打开：

```text
http://127.0.0.1:8787
```

## 3. 运行环境

客户电脑建议环境：

- Windows 10 / Windows 11
- Python 3.11 或 Python 3.12
- Chrome 或 Edge 浏览器
- 可访问所配置的 AI 接口服务
- 如需自动发布小红书，需要可正常登录小红书账号
- 如需 Facebook 发布，需要可正常登录 / 配置 Facebook Pages 权限

普通客户只运行程序时不需要 Go。只有重新编译 `xiaohongshu-mcp.exe` 时才需要 Go 1.22 或更高版本。

## 4. 交付目录结构

建议交付目录保持如下结构：

```text
lumina-jewelry-studio/
  server.py
  start.bat
  .env.example
  Dockerfile
  compose.yaml
  static/
    index.html
    app.js
    styles.css
    assets/
  tools/
    facebook_mcp/
      facebook_mcp.py
    xiaohongshu_mcp/
      xiaohongshu-mcp.exe
  data/
```

`data/` 是运行数据目录，首次启动会自动创建或补齐：

- `data/generated_images/`：AI 生成后的图片。
- `data/publish_media/`：发布中心本地上传的图片 / 视频，以及生成后转存的视频。
- `data/video_references/`：视频生成参考图、参考视频、参考音频。
- `data/runtime_settings.json`：网页中保存的服务配置。
- `data/publish_jobs.json`：发布记录。
- `data/admin_auth.json`：本地后台账号。

## 5. 首次登录

首次启动后访问：

```text
http://127.0.0.1:8787
```

默认账号：

```text
账号：admin
密码：Admin@123456
```

首次登录后建议立即修改默认密码。

如果不想使用默认账号，也可以在 `.env` 中设置固定管理员账号：

```env
ADMIN_USERNAME=your_admin
ADMIN_PASSWORD=your_password
```

注意：设置 `ADMIN_USERNAME` 和 `ADMIN_PASSWORD` 后，系统会优先使用环境变量中的管理员账号。

## 6. 配置方式

有两种配置方式：

1. 在网页里配置：进入“连接设置”，填写接口地址、模型和密钥，点击保存。
2. 在 `.env` 文件里配置：复制 `.env.example` 为 `.env`，提前写好服务参数。

网页里保存的配置会写入：

```text
data/runtime_settings.json
```

`.env` 和 `runtime_settings.json` 都属于敏感配置文件，交付给客户前不要包含自己的密钥。

## 7. 最小配置示例

复制 `.env.example` 为 `.env`：

```powershell
Copy-Item .env.example .env
```

最小配置示例：

```env
PORT=8787

DEFAULT_ADMIN_USERNAME=admin
DEFAULT_ADMIN_PASSWORD=Admin@123456
SECURE_COOKIE=false

IMAGE_API_BASE_URL=https://www.chaomoapi.com/v1
IMAGE_API_KEY=
IMAGE_DEFAULT_MODEL=gpt-image2-1K

LLM_API_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_API_KEY=
LLM_MODEL=qwen-plus

FACEBOOK_PUBLISH_MODE=mcp_http
FACEBOOK_MCP_ENDPOINT=http://127.0.0.1:18070
FACEBOOK_MCP_ACCESS_TOKEN=

XHS_PUBLISH_MODE=mcp_http
XHS_PUBLISH_ENDPOINT=http://127.0.0.1:18060
XHS_ACCESS_TOKEN=
```

密钥也可以不写在 `.env` 中，启动后在网页“连接设置”中填写。

## 8. 图片生成配置

图片生成使用 OpenAI 兼容图片接口。当前默认示例为超模接口：

```env
IMAGE_API_BASE_URL=https://www.chaomoapi.com/v1
IMAGE_API_KEY=你的生图接口密钥
IMAGE_DEFAULT_MODEL=gpt-image2-1K
```

网页路径：

```text
连接设置 -> 智能体 Code 生图连接
```

说明：

- 可以保存多个生图连接。
- 每个连接可独立填写 Base URL、API Key、默认模型。
- 密钥只保存在服务端，不会返回给浏览器。
- 保存后点击“识别模型并保存”，系统会识别当前接口支持的模型和比例。

## 9. LLM 文案生成配置

LLM 文案生成用于发布中心自动生成：

- 标题
- 正文
- 话题标签

网页路径：

```text
连接设置 -> LLM 文案生成
```

发布页使用方式：

1. 进入“发布中心”。
2. 先选择要发布的图片或视频。
3. 点击“根据素材生成文案”。
4. 系统会自动回填标题、正文和话题标签。

### 9.1 使用千问 / 阿里云百炼

推荐配置：

```text
API Base URL:
https://dashscope.aliyuncs.com/compatible-mode/v1

模型:
qwen-plus

API Key:
填写阿里云百炼 / DashScope API Key
```

可选模型示例：

```text
qwen-plus
qwen-turbo
qwen-max
```

注意：

- Base URL 不要填写 `/chat/completions`，程序会自动拼接。
- 如果使用百炼工作空间专属地址，请按阿里云控制台提供的地址填写，例如：

```text
https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1
```

- 模型名必须是当前账号和工作空间可调用的模型名。

### 9.2 使用 OpenAI 官方 API

配置示例：

```text
API Base URL:
https://api.openai.com/v1

模型:
gpt-4o-mini

API Key:
填写 OpenAI 控制台生成的 API Key
```

注意：

- ChatGPT Plus / Pro 订阅不等于 OpenAI API 余额。
- LUMINA 调用的是 OpenAI API，需要在 OpenAI Platform 中有可用额度。
- 如果页面提示 `You have no credits remaining`，说明 API 余额不足，需要到 OpenAI Platform Billing 中充值或更换有余额的 API Key。

### 9.3 使用超模或其他 OpenAI 兼容接口

配置示例：

```text
API Base URL:
https://www.chaomoapi.com/v1

模型:
填写该平台支持的聊天模型名

API Key:
填写该平台提供的密钥
```

注意：

- LLM 文案生成需要聊天模型，不要填写图片模型。
- 例如 `gpt-image2-1K` 是图片模型，不适合填在 LLM 文案生成里。
- 该接口必须兼容 `/chat/completions`。

## 10. 视频生成配置

视频生成与图片生成使用同一套“生图连接”管理能力，但视频模型应选择视频接口支持的模型。

发布中心和视频生成页支持上传参考素材：

- 参考图最多 9 张。
- 参考视频最多 3 个。
- 参考音频最多 3 个。

参考素材保存目录：

```text
data/video_references/
```

生成后的视频会保存到：

```text
data/publish_media/
```

发布中心可以直接选择本地视频发布。

## 11. 小红书发布配置

默认使用本地 xiaohongshu-mcp：

```env
XHS_PUBLISH_MODE=mcp_http
XHS_PUBLISH_ENDPOINT=http://127.0.0.1:18060
```

程序文件位置：

```text
tools/xiaohongshu_mcp/xiaohongshu-mcp.exe
```

网页配置步骤：

1. 双击 `start.bat` 启动服务。
2. 打开“连接设置”。
3. 小红书发布方式选择 `xiaohongshu-mcp 本地服务`。
4. 服务地址填写 `http://127.0.0.1:18060`。
5. 点击“校验配置”。
6. 按页面提示扫码登录小红书。

如果 `xiaohongshu-mcp.exe` 放在其他目录，可在启动前设置：

```powershell
$env:XHS_MCP_EXE="D:\your-path\xiaohongshu-mcp.exe"
$env:XHS_MCP_DIR="D:\your-path"
.\start.bat
```

重要说明：

- 小红书 MCP 是浏览器自动化方式，不是小红书官方开放 API。
- 平台可能提示“疑似使用第三方工具或脚本”。
- 正式给客户使用时，建议默认采用半自动流程：系统准备素材和文案，最终发布前由人工确认。
- 不建议高频、连续、批量测试发布。

## 12. Facebook 发布配置

默认使用本地 Facebook MCP：

```env
FACEBOOK_PUBLISH_MODE=mcp_http
FACEBOOK_MCP_ENDPOINT=http://127.0.0.1:18070
```

脚本位置：

```text
tools/facebook_mcp/facebook_mcp.py
```

手动启动：

```powershell
python .\tools\facebook_mcp\facebook_mcp.py --port 18070
```

如果客户使用 Meta 官方 Graph API，可改为：

```env
FACEBOOK_PUBLISH_MODE=graph_api
FACEBOOK_GRAPH_VERSION=v24.0
FACEBOOK_PAGE_ID=你的 Page ID
FACEBOOK_PAGE_ACCESS_TOKEN=你的 Page Access Token
```

Graph API 模式需要客户自行准备 Meta 应用、页面权限和有效 Page Access Token。

## 13. 发布中心使用流程

图片发布：

1. 在创作台生成图片，或在素材库中准备好图片。
2. 进入发布中心。
3. 从“素材库图片”中选择要发布的图片。
4. 点击“根据素材生成文案”，自动生成标题、正文和标签。
5. 人工检查和修改文案。
6. 选择发布渠道。
7. 选择立即发布或定时发布。
8. 点击“确认并发布”。

视频发布：

1. 在视频生成页生成视频，或在发布中心上传本地视频。
2. 进入发布中心。
3. 从“素材库视频”中选择视频。
4. 生成或手动填写文案。
5. 选择小红书渠道。
6. 点击“确认并发布”。

限制：

- 小红书视频发布一次只支持 1 个视频。
- Facebook 当前主要支持图片发布。
- 只发视频时，请取消 Facebook 渠道。

发布记录保存到：

```text
data/publish_jobs.json
```

## 14. 手动启动命令

只启动 LUMINA 主服务：

```powershell
python server.py
```

启动小红书 MCP：

```powershell
.\tools\xiaohongshu_mcp\xiaohongshu-mcp.exe -port :18060
```

启动 Facebook MCP：

```powershell
python .\tools\facebook_mcp\facebook_mcp.py --port 18070
```

健康检查：

```powershell
Invoke-RestMethod http://127.0.0.1:8787/api/health
```

正常返回：

```json
{"status":"ok"}
```

## 15. Docker 部署说明

项目包含：

```text
Dockerfile
compose.yaml
```

启动命令：

```powershell
docker compose up -d --build
```

访问地址：

```text
http://127.0.0.1:8787
```

Docker Compose 会将数据保存到 Docker volume：

```text
lumina-data
```

重要限制：

- Docker 只建议部署 LUMINA 主服务。
- 小红书 MCP 和 Facebook MCP 涉及本机浏览器自动化，不建议放入 Docker。
- Windows 客户端交付时，优先使用 `start.bat` 本地部署。
- 如果使用 Docker，发布服务建议改成官方或企业中转接口，不建议依赖本机浏览器自动化。

## 16. 客户交付前清理

交付给客户前，请确认不要包含自己的账号、密钥和测试数据。

建议清理：

```powershell
Remove-Item -Recurse -Force .\__pycache__ -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force .\data\admin_auth.json -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force .\data\runtime_settings.json -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force .\data\publish_jobs.json -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force .\data\generated_images\* -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force .\data\publish_media\* -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force .\data\video_references\* -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force .\data\xhs_publish_images\* -ErrorAction SilentlyContinue
```

不要交付：

- 你的 `.env`
- 你的 API Key
- 你的 OpenAI / 千问 / 超模密钥
- 你的 Facebook Token
- 你的小红书登录状态
- 你的测试发布记录
- 你的个人素材
- `__pycache__/`

可以交付：

- `server.py`
- `start.bat`
- `.env.example`
- `Dockerfile`
- `compose.yaml`
- `static/`
- `tools/`
- 空的 `data/` 目录

## 17. 常见问题

### 页面打不开

检查主服务是否启动：

```powershell
Invoke-RestMethod http://127.0.0.1:8787/api/health
```

如果端口被占用，先关闭旧的 `python.exe server.py` 进程，或修改 `PORT`。

### 登录失败

如果使用默认账号：

```text
admin / Admin@123456
```

如果已经生成过 `data/admin_auth.json`，默认账号可能已被修改。交付前可删除该文件，让客户首次启动重新初始化账号。

### LLM 测试失败：OpenAI 没有 credits

错误类似：

```text
You have no credits remaining
```

说明 OpenAI API 余额不足。ChatGPT Plus / Pro 不等于 API 余额。需要到 OpenAI Platform Billing 充值，或更换有 API 余额的 Key。

### LLM 测试失败：千问连接失败

推荐先确认配置：

```text
API Base URL: https://dashscope.aliyuncs.com/compatible-mode/v1
模型: qwen-plus
```

注意：

- 不要把 `/chat/completions` 写进 Base URL。
- 不要把 DeepSeek 模型名误填为千问模型。
- API Key 必须来自阿里云百炼 / DashScope。
- 如果使用工作空间专属域名，填写控制台提供的完整 compatible-mode 地址。

### LLM 返回内容不是有效 JSON

处理方式：

1. 确认模型支持 OpenAI 兼容 `/chat/completions`。
2. 换用 `qwen-plus`、`gpt-4o-mini` 等稳定聊天模型。
3. 重新点击“测试文案服务”。

### 生图连接无法识别模型

检查：

- Base URL 是否正确。
- API Key 是否正确。
- 账号是否有余额或调用权限。
- 模型接口是否兼容当前平台。
- 网络是否能访问该接口。

### 小红书校验失败

检查 MCP 是否启动：

```powershell
Invoke-RestMethod http://127.0.0.1:18060/api/v1/login/status
```

如果端口不通：

- 检查 `tools/xiaohongshu_mcp/xiaohongshu-mcp.exe` 是否存在。
- 重新运行 `start.bat`。
- 查看是否被安全软件拦截。

### 小红书发布卡住

通常是 MCP 浏览器自动化流程卡住。

处理方式：

1. 关闭发布弹窗。
2. 结束 `xiaohongshu-mcp.exe`。
3. 重新运行 `start.bat`。
4. 重新校验小红书登录状态。
5. 再次发布前减少连续发布频率。

### 小红书提示账号风险或违规预警

这是平台对第三方工具或脚本自动化的风险提示。

建议：

- 降低发布频率。
- 避免连续批量测试。
- 改为半自动发布，由人工在平台页面最终确认。

### Facebook 发布失败

检查：

- 本地 Facebook MCP 是否启动。
- Facebook 账号是否登录。
- 如果使用 Graph API，检查 Page ID 和 Page Access Token。
- Token 是否具备页面发布权限。
- 图片 URL 是否能被 Facebook 访问。

### 视频发布失败

检查：

- 视频文件是否存在。
- 视频文件是否为空。
- 视频格式是否为常见 MP4 / MOV / WEBM。
- 小红书一次是否只选择了 1 个视频。
- 只发视频时是否取消了 Facebook 渠道。
- 小红书账号是否弹出额外验证。

## 18. 安全说明

- 所有密钥只应保存在服务端配置中，不要写入前端代码。
- 交付客户前必须清理自己的 `runtime_settings.json` 和 `.env`。
- 客户应自行填写自己的 API Key、发布账号和平台 Token。
- 正式生产环境建议使用 HTTPS 和安全 Cookie：

```env
SECURE_COOKIE=true
```

- 内网本地部署可以保持：

```env
SECURE_COOKIE=false
```

## 19. 交付验收清单

交付前建议逐项确认：

- 能双击 `start.bat` 启动。
- `http://127.0.0.1:8787` 能打开。
- 默认账号能登录，或客户能创建管理员账号。
- 生图连接能保存并识别模型。
- LLM 文案服务测试通过。
- 发布中心选择素材后能生成标题、正文和标签。
- 小红书 MCP 能启动并显示登录状态。
- Facebook MCP 或 Graph API 配置符合客户实际需求。
- 交付包中不包含你的密钥、账号 cookies、测试素材和发布记录。
