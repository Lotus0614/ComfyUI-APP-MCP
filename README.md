# ComfyUI MCP Server

[中文](./README.md) | [English](./README_EN.md)

把 ComfyUI 工作流包装成 MCP 工具，让 AI 助手可以像调用普通工具一样查询模板、执行工作流、串联多步生成，并处理图片等媒体结果。插件自带模板绑定界面，不依赖 ComfyUI App Mode。

如果有 BUG 或想要的功能，可以加群 `1082160486` 或提 issue。

## 适合什么场景

- **给 AI 暴露 ComfyUI 能力**：AI 只需要填写模板参数，不需要理解节点图。
- **自带模板绑定界面**：在管理弹窗里选择工作流、勾选要暴露的输入控件和输出节点、编写模板文档，无需在节点图里做标记。
- **批量与多步执行**：一次调用可运行多个独立任务，也可把前一步输出继续交给下一步处理。
- **查询本地模型**：支持让 AI 查询 `checkpoints`、`loras`、`vae` 等模型目录。

## 快速开始

1. 安装插件（二选一）：
    - **通过 ComfyUI Manager 安装（推荐）**：打开 ComfyUI Manager，搜索 `app mode mcp`，点击安装。
    - **通过 Git 安装**：把仓库克隆到 ComfyUI 的 `custom_nodes` 目录：

        ```bash
        cd ComfyUI/custom_nodes
        git clone https://github.com/Luo-Lotus/ComfyUI-APP-MCP.git
        cd ComfyUI-APP-MCP
        # 请使用实际启动 ComfyUI 的 Python；虚拟环境需先激活
        python -m pip install -r requirements.txt
        ```

        Windows 便携包请在 `ComfyUI_windows_portable` 目录使用包内的 Python 安装依赖：

        ```powershell
        .\python_embeded\python.exe -m pip install -r .\ComfyUI\custom_nodes\ComfyUI-APP-MCP\requirements.txt
        ```

2. 启动或重启 ComfyUI。启动时会自动迁移旧版本模板与旧设置（详见下文「升级迁移」）。
3. 在 ComfyUI 中保存好要暴露的工作流。可选：在工作流里放置 `MarkdownNote` 节点作为模板素材，新建模板时会自动预填：
    - 标题为 `title` 的节点 → 模板标题
    - 标题为 `description` 的节点 → 模板描述
    - 其他标题（如 `README`）→ 模板文档章节
4. 点击顶部工具栏的插件图标（插头图标）打开管理弹窗，切到 **模板**，点击 **+ 从工作流新建**，选择工作流后点击 **加载并绑定**。
    - 插件会在浏览器里把工作流转成 API Prompt，并列出可绑定的节点、控件和输出槽。
5. 在模板编辑器里完成配置：
    - **基本信息**：模板名（创建后不可改）、标题、描述
    - **输入绑定**：在左侧节点列表中勾选要暴露的控件；右侧可修改对外名称和默认值。类型会自动推断为 `string / number / boolean / object / array`，不需要手选
    - **输出绑定**：勾选作为输出的节点并命名；输出按节点提取，通常选择包含 Save Image 等保存节点的节点
    - **模板文档**：添加任意多份 Markdown 文档
6. 点击 **保存模板**。之后可在模板列表里 **编辑**、**重新生成 API Prompt**、**禁用/启用** 或 **删除**。
7. 在 MCP 客户端连接 `http://127.0.0.1:<ComfyUI 端口>/app-mcp` 或 `http://127.0.0.1:8189/mcp`。
8. 让 AI 先调用 `list_templates()`，再调用 `get_template()`、`run_template()` 或 `run_templates()`。

工作流后续有修改时，在模板列表点击 **重新生成 API Prompt**（或在编辑器中点击 **从工作流重新加载**）。已有绑定会按 `(api_key, widget)` 自动重新匹配，找不到对应控件的绑定会标记为失效；如果输入参数发生变化，提醒 AI 重新读取模板。

如果希望每次运行自动随机 seed，把控件名或对外输入名设为 `seed`，运行时就会自动填入随机值，AI 不需要传这个参数；其他输入不会自动随机。也可以在模板 JSON 中给输入显式加上 `"auto_random": true`。

## 连接地址

| 入口             | 地址                                      | 说明                                |
| ---------------- | ----------------------------------------- | ----------------------------------- |
| ComfyUI 代理入口 | `http://127.0.0.1:<ComfyUI 端口>/app-mcp` | 通过 ComfyUI 端口访问 MCP           |
| MCP 直接入口     | `http://127.0.0.1:8189/mcp`               | 随 ComfyUI 一起启动，和上面用法一致 |

MCP 客户端配置示例：

```json
{
    "mcpServers": {
        "comfyui": {
            "url": "http://127.0.0.1:<ComfyUI 端口>/app-mcp"
        }
    }
}
```

也可以把 `url` 换成：

```text
http://127.0.0.1:8189/mcp
```

远程访问 ComfyUI 时，使用 `python main.py --listen` 启动。

局域网或远程访问时，把 `127.0.0.1` 换成实际 ComfyUI/MCP 机器地址。更多部署方式见 [独立部署与远程访问](./docs/zh/standalone.md)。

## 常用工具

| 工具                                          | 用途                                             | 什么时候用                                                                |
| --------------------------------------------- | ------------------------------------------------ | ------------------------------------------------------------------------- |
| `list_templates()`                            | 查看可用模板                                     | 开始任务前先查有哪些能力                                                  |
| `get_template(name)`                          | 读取模板参数、输出、文档入口                     | 执行前确认参数怎么填                                                      |
| `read_template_doc(name, title)`              | 读取模板的扩展说明                               | `description` 提到更多文档时使用                                          |
| `update_template_doc(name, title, content)`   | 修改/追加模板文档章节                            | 需要让 AI 维护模板文档时；需在设置中开启「启用更新模板文档」              |
| `get_template_authoring_guide()`              | 返回纯文本模板编写指南（创建/修改模板、schema、实际路径） | Agent 想自行创建或修改模板时调用；由设置中「暴露模板编写指南工具」控制    |
| `run_template()`                              | 执行单个模板                                     | 文生图、图生图、放大、加密等单步任务                                      |
| `run_templates()`                             | 批量或多步骤运行模板并返回每一步结果             | 同一模板多次调用，或生成 → 放大等关联任务                                 |
| `upload_image(source)`                        | 上传用户提供的新图片（兼容接口）                 | 仅需独立上传结果时使用；模板参数优先使用 `@{ref}`，返回 `image` + `tip`    |
| `list_models(folder, keywords)`               | 查询模型目录                                     | 需要选择 checkpoint、LoRA、VAE 时；支持空格/`&` AND、`\|` OR            |
| `get_template_result()`                       | 查询或继续等待结果                               | `run_template` 超时或异步等待时                                           |

完整参数、返回结构和示例见 [工具参考](./docs/zh/tools.md)。

## 前端管理

点击顶部工具栏的插件图标即可打开管理弹窗（所有设置都不再放在 ComfyUI Settings 面板中）：

- **模板列表**：搜索、从工作流新建、编辑、重新生成 API Prompt、启用/禁用、删除
- **模板编辑器**：
    - 基本信息：模板名、标题、描述
    - 输入绑定：按节点搜索并勾选控件，设置对外名称和默认值
    - 输出绑定：勾选输出节点并命名
    - 模板文档：多份 Markdown 文档
- **设置**：运行超时、最大并发、模板令牌开关/次数/有效期、启用更新模板文档、暴露模板编写指南工具、图片嵌入工作流元数据
- **维护**：清空上传图片缓存

### 模板与设置如何保存

- 绑定锚点是 API Prompt 的 `(api_key, widget)`；API Prompt 由浏览器端 `app.graphToPrompt()` 生成，不再解析 ComfyUI UI 工作流格式。UI 工作流只作为不透明数据保存在模板里，用于图片元数据，不再写入运行参数。
- 模板文件位于插件目录的 `templates/<模板名>.json`，使用 `schema_version: 2`：

    ```json
    {
      "schema_version": 2,
      "name": "txt2img.app",
      "title": "文生图",
      "description": "模板说明",
      "disabled": false,
      "docs": { "usage": "Markdown 文档内容" },
      "api_prompt": { "3": { "class_type": "KSampler", "inputs": { "...": "..." } } },
      "inputs": {
        "prompt": { "api_key": "6", "widget": "text", "type": "string", "widget_type": "STRING", "default": "..." }
      },
      "outputs": {
        "image": { "api_key": "9", "type": "image", "comfy_type": "IMAGE", "title": "Save Image" }
      },
      "workflow": { "nodes": [], "links": [] }
    }
    ```

- 模板文档保存在模板 JSON 的 `docs` 字段中；运行时不再读取 `MarkdownNote`，修改文档也不会回写用户的 ComfyUI 工作流文件。
- 运行设置保存在插件目录的 `mcp_settings.json`（可用 `MCP_SETTINGS_FILE` 指定其他路径），在弹窗的「设置」里修改会立即持久化。

### 升级迁移

插件启动时自动执行一次幂等迁移，不需要手动操作：

- 旧版模板（没有 `schema_version` 或版本小于 2）会升级为 v2：输入/输出类型转为基础类型并保留 `widget_type`，名为 `seed` 的输入标记 `auto_random`，工作流里非 `title`/`description` 的 `MarkdownNote` 导入到 `docs`，旧绑定字段清理掉。旧模板可以继续直接运行，不需要重新绑定。
- 如果插件自己的 `mcp_settings.json` 还不存在，会从 ComfyUI 的 `user/default/comfy.settings.json` 一次性导入旧的 `MCPServer.*` 设置项；已有设置文件时不会覆盖。
- 迁移失败只记录日志，不会阻塞启动。

更多说明见 [工具参考：前端管理](./docs/zh/tools.md#comfyui-前端管理)。

## 文档导航

| 文档                                          | 内容                                                       |
| --------------------------------------------- | ---------------------------------------------------------- |
| [工具参考](./docs/zh/tools.md)                | MCP 工具参数、返回格式、模板串联、上传图片、模型查询、前端管理 |
| [独立部署与远程访问](./docs/zh/standalone.md) | 环境变量、独立配置、媒体代理、客户端连接                   |
| [故障排查](./docs/zh/troubleshooting.md)      | 模板为空、输出为空、图片输入、远程访问、日志               |
| [开发说明](./docs/zh/development.md)          | 代码结构、测试建议、开发命令                               |
| [数据流程](./data-flow.md)                    | 模板创建、执行与迁移的数据流                               |
| [文档索引](./docs/README.md)                  | 中英文文档入口                                             |

## 最常见问题

### 创建模板时找不到工作流

模板新建弹窗只列出 ComfyUI 服务器已保存的工作流（位于 ComfyUI `user/default/workflows`）。请先在 ComfyUI 里 **Save** 保存工作流；仅用 **Export** 导出到本地不会出现在列表里。

插件模式会自动读取 ComfyUI 的实际启动端口，使用自定义端口时无需额外配置。如果需要覆盖自动检测的地址，可在启动前设置：

```bash
COMFYUI_URL=http://<ComfyUI 主机>:<端口>
```

### AI 填入的输入字段不生效

确保 AI 传入的参数名与 `get_template()` 返回的模板参数完全一致。

不要把节点的自定义 UI 选项直接绑定为输入，AI 无法识别这类选项。可以改绑自定义 UI 上方的数据内容输入框；该输入框通常保存了自定义 UI 中选择的实际数据。确认其中的数据格式后，在模板的 `description` 或模板文档中说明字段结构和填写方法。

工作流改动过时，在模板列表点击 **重新生成 API Prompt**，确认原绑定没有变成「失效」，再让 AI 重新调用 `get_template()`。

### 接入 AstrBot 等平台后图片发不出来

检查模板编辑器的 **输出绑定** 是否勾选了包含保存图片节点（Save Image）的节点，并且给输出起了清晰的对外名称。

确认 AI 调用平台发送工具时参数类型正确。常见错误是把图片 URL 填到 `path` 这类本地文件路径参数里；如果平台工具区分 `url`、`image_url`、`file`、`path`，应按工具要求传对应字段。

### 想让 AI 自己创建或修改模板

在弹窗的「设置 → 运行设置」确认已开启 **暴露模板编写指南工具**，然后让 AI 调用 `get_template_authoring_guide()`。该工具会返回一份 Markdown 指南，包含已经拼好的模板目录、设置文件、工作流目录、插件 API 地址，以及模板 JSON schema、从工作流创建模板和修改模板的步骤。AI 也可以通过插件 HTTP API（`/mcp-server/api/templates`）或直接编辑 `templates/*.json` 来修改模板。

更多排查方式见 [故障排查](./docs/zh/troubleshooting.md)。
