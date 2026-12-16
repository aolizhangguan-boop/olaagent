# olaagent 发布渠道清单

版本 12.16.0.10，仓库 <https://github.com/aolizhangguan-boop/olaagent>，新版 logo（白底黑图小女孩面对笔记本），
Python 3.8+ / Node.js 16+ 双运行时二选一。

> **诚实标注：本目录所有渠道都还没有正式发布。**
> manifest / formula 里指向 GitHub Release / tag 的 URL 现在会 404，
> 所有 SHA256 都是全零占位符（`0000…0000`，64 个 0）。
> 发布时必须按下面每节的步骤替换占位符，并实测安装成功后才能对外宣传。
> 本次工作没有发布 GitHub、没有打 tag、没有 git commit。

## 发布产物命名约定（各渠道共用，先定死再发）

先在 GitHub 打 tag `v12.16.0.10` 并建 Release，上传以下产物，文件名不要改
（winget / Scoop 的 URL 和 desktop 打包配置的 `artifactName` 都按这个名字写的）：

| 产物 | 来源 | 谁在用 |
|---|---|---|
| `olaagent-12.16.0.10-portable.exe` | `desktop/` 里 `npm run dist:win` 的 portable 产物 | winget |
| `olaagent-12.16.0.10-setup.exe` | 同上，NSIS 安装包 | Release 页手动下载 |
| `olaagent-12.16.0.10.zip` | 仓库源码 zip，**zip 根目录直接含** `bin/`、`node/`、`olaagent/`（不要再套一层文件夹） | Scoop |
| `v12.16.0.10.tar.gz` | GitHub 按 tag 自动生成的源码 tarball，不用手动传 | Homebrew |

算 SHA256：

```powershell
# Windows PowerShell
Get-FileHash .\olaagent-12.16.0.10-portable.exe -Algorithm SHA256
Get-FileHash .\olaagent-12.16.0.10.zip -Algorithm SHA256
```

```bash
# macOS / Linux
shasum -a 256 olaagent-12.16.0.10.zip
curl -fsSL https://github.com/aolizhangguan-boop/olaagent/archive/refs/tags/v12.16.0.10.tar.gz | shasum -a 256
```

## 1. winget（Windows）

文件：`packaging/winget/aolizhangguan-boop.olaagent.yaml`
（PackageIdentifier `aolizhangguan-boop.olaagent`，portable exe，`Commands: [olaagent]`）

发布步骤：

1. Release 上传 `olaagent-12.16.0.10-portable.exe` 后，算 SHA256，
   替换 yaml 里全零的 `InstallerSha256`。
2. 本地验证：`winget validate --manifest packaging\winget`，
   再 `winget install --manifest packaging\winget` 实装一次，
   确认能打开仪表盘、`olaagent` 命令别名可用。
3. 上架官方源：microsoft/winget-pkgs 仓库**不接受单文件 singleton manifest**，
   需拆成 version / installer / locale 三个文件。推荐装
   [wingetcreate](https://github.com/microsoft/winget-create) 后运行
   `wingetcreate update aolizhangguan-boop.olaagent` 按提示生成并提 PR；
   首次上架用 `wingetcreate new <portable exe 的 URL>`。
4. 用户安装命令（上架后）：`winget install aolizhangguan-boop.olaagent`

## 2. Scoop（Windows）

文件：`packaging/scoop/olaagent.json`

- `url` 指向 Release 的 `olaagent-12.16.0.10.zip`，`hash` 为全零占位，发布时替换。
- zip 里没有现成 exe：`installer.script` 在安装时生成 `olaagent.cmd` 包装脚本
  （优先 Python 跑 `olaagent\agent.py`，没有再用 Node 跑 `bin\olaagent.js`，
  都没有则提示安装；提示语用英文 ASCII，避免 .cmd 文件编码乱码），
  `bin: olaagent.cmd` 让 Scoop 为它建 shim。
- 运行时二选一用 `suggest` 表达（`python` / `nodejs-lts`），不强制 `depends`。
- `checkver` + `autoupdate` 已配 GitHub 源，新版打 tag 后可自动更新 manifest 的
  version / url / hash（autoupdate 的 hash 靠 Scoop 下载新 zip 后计算）。

发布步骤：

1. Release 上传符合上表结构的 `olaagent-12.16.0.10.zip`，算 SHA256 替换 `hash`。
2. 建一个 Scoop bucket 仓库（例如 `aolizhangguan-boop/scoop-bucket`），
   把 `olaagent.json` 放到 bucket 仓库的 `bucket/` 目录下推送。
3. 实测：`scoop bucket add olaagent https://github.com/aolizhangguan-boop/scoop-bucket`，
   然后 `scoop install olaagent`，跑 `olaagent setup` / `olaagent chat` 验证垫片。
   （bucket 仓库名是示例，发布时以实际建的为准，README 里的安装命令要同步改。）

## 3. Homebrew（macOS / Linux）

文件：`packaging/homebrew/olaagent.rb`

- `url` 是 tag `v12.16.0.10` 的 GitHub tarball，`sha256` 为全零占位，发布时替换。
- 运行时二选一：Homebrew 的 `depends_on` 表达不了「或」，formula 默认选
  `python@3.12`，包装脚本用它跑 `olaagent/agent.py`；改走 Node 的改法写在
  formula 文件头注释里。两个运行时共用同一份配置和记忆。
- 安装布局：源码整体进 `libexec/`，`bin/olaagent` 是生成的包装脚本。

发布步骤：

1. 打 tag `v12.16.0.10` 并推送，下载 tarball 算 SHA256 替换 formula 里的全零值。
2. 建 tap 仓库（Homebrew 约定仓库名以 `homebrew-` 开头，
   例如 `aolizhangguan-boop/homebrew-olaagent`），
   把 `olaagent.rb` 放到 tap 仓库的 `Formula/` 目录下推送。
3. 实测：`brew tap aolizhangguan-boop/olaagent`（tap 名按实际仓库名），
   `brew install olaagent`，再 `brew test olaagent`、`brew audit --strict olaagent`，
   并真机跑一次 `olaagent setup` 确认数据目录可写（见「已知限制」）。
   （tap 仓库名是示例，发布时以实际建的为准。）

## 4. Docker

文件：仓库根目录 `Dockerfile` + `docker-compose.yml`

- 镜像：`python:3.12-slim` + Debian 的 `nodejs`，双运行时都在；
  只拷 `olaagent/` 与 `node/`，零第三方依赖，不跑 pip/npm install。
- 端口：容器内 `EXPOSE 8765`；compose 把宿主机端口只绑
  `127.0.0.1:8765:8765`，本机浏览器能开，局域网/公网连不进来。
  **不要改成 `8765:8765`**，那会把带 API Key 的本地服务暴露到所有网卡。
- 持久化：named volume `olaagent-data` → `/app/olaagent/data`，
  `olaagent-workspace` → `/app/olaagent/workspace`。
- 非 root 用户 `ola`（uid 10001）运行，带 `/api/health` 健康检查。

用法：

```bash
docker compose build
docker compose run --rm olaagent python olaagent/agent.py setup  # 首次配置
docker compose up -d
# 浏览器打开 http://127.0.0.1:8765
```

> 程序已支持 `OLA_HOST` 环境变量（默认 127.0.0.1，Docker 里设 0.0.0.0）。
> olaagent 默认只监听 `127.0.0.1`；容器里必须监听 `0.0.0.0`（只在容器网络内），
> 宿主机映射的端口才连得进来。本次只在 Dockerfile / compose 里写了
> `OLA_HOST=0.0.0.0`，程序会读取并绑容器内全部网卡。
> 但宿主机访问 `http://127.0.0.1:8765` 连不上。
> 默认仍 `127.0.0.1`，
> 仅显式设为 `0.0.0.0` 时才放宽），并实测 compose 端口通。
>
> ⚠️ 构建前确认本地 `olaagent/` 里没有 `config.json`（API Key）/ `data/` 等
> 私人数据，否则会被 `COPY` 打进镜像层。本次未新建 `.dockerignore`，
> 正式发镜像前建议补上并排除 `config.json`、`data/`、`__pycache__/`、`.git/`。

## 5. 桌面端（Electron）

文件：`desktop/package.json`（electron-builder 配置）、`desktop/main.js`、
图标 `desktop/assets/icon.ico`（Windows，新版 logo）/ `icon.png`（macOS/Linux）。

- Windows 目标：`nsis`（安装包）+ `portable`（免安装单文件），产物名已固定为
  `olaagent-<版本>-setup.exe` / `olaagent-<版本>-portable.exe`，与上表约定一致。
- `extraResources` 把仓库的 `olaagent/` 与 `node/` 打进安装包的 `resources/`，
  并排除 `tests/`、`__pycache__/`、`config.json`、`data/`，避免把私人数据打进包。
- 打包命令（需在 Windows 上执行）：`cd desktop && npm install && npm run dist:win`，
  产物在 `desktop/dist/`，上传到 GitHub Release 后 winget 渠道才能用。
- macOS `dmg` / Linux `AppImage` 目标已配，但图标目前只有 `icon.png`，
  macOS 正式发布前建议补 `icon.icns` 并真机验证；未签名包在 Windows/macOS
  都会有系统安全提示，属正常现象，发布说明里要提前告诉用户。

## 占位符清单（发布时逐项替换/确认）

| 位置 | 占位内容 | 替换方法 |
|---|---|---|
| `packaging/winget/aolizhangguan-boop.olaagent.yaml` | `InstallerSha256` 全零；`InstallerUrl` 指向未发布的 Release | 上传 portable exe 后 `Get-FileHash` 算真实值 |
| `packaging/scoop/olaagent.json` | `hash` 全零；`url` 指向未发布的 Release zip | 上传 zip 后算 SHA256 替换 |
| `packaging/homebrew/olaagent.rb` | `sha256` 全零；`url` 指向未打的 `v12.16.0.10` tag | 打 tag 后下载 tarball 算 SHA256 替换 |
| `Dockerfile` / `docker-compose.yml` | 无 | 程序已支持 `OLA_HOST`，构建前确认无私人 config.json |
| Scoop bucket / Homebrew tap 仓库名 | 本文件里是示例名 | 实际建仓后同步改安装命令文案 |

## 已知限制（发布前需处理或在发布说明中写明）

1. **Docker**：程序已支持 `OLA_HOST`；发布前实际 `docker build` 验证一次。
2. **数据目录与程序目录未分离**：`config.json` / `memory.md` 等在程序目录内。
   Docker 只持久化了 `data/` 与 `workspace/`；Scoop / Homebrew 升级前建议
   `olaagent backup create`。长远应支持独立数据目录（如 `OLA_AGENT_HOME`
   指向用户目录），再给各渠道补持久化挂载。
3. **winget 官方源需三文件 manifest**：本目录是单文件 singleton，
   只能本地验证；上架走 wingetcreate 生成三文件提 PR。
4. **桌面端未签名、macOS 缺 icns**：见第 5 节。
5. **`.dockerignore` 未建**：见第 4 节构建前检查。
