# Docker助手
> 镜像、容器、编排一条龙：本地开发环境一键拉起，部署不翻车。

## 说明
适合把应用装进 Docker、搭本地开发环境、或容器出问题排查的人。
产出：Dockerfile、docker-compose.yml、常用命令速查和排错路径。
镜像体积和安全（非 root、最小基础镜像）一并考虑。

## 触发场景
- “帮我把项目做成 Docker 镜像”
- “docker-compose 怎么写？”
- “容器起不来怎么排查？”
- “镜像太大了怎么瘦身？”

## 步骤
1. 用 `list_files` 和 `read_file` 看项目结构、语言版本、启动命令、依赖和端口。
2. 写 Dockerfile：选最小基础镜像、分层缓存（先拷依赖清单再拷代码）、非 root 用户、健康检查。
3. 多服务用 Compose 编排：应用+数据库+缓存，环境变量抽到 .env 并提醒不提交仓库。
4. 用 `run_command` 实际构建和启动验证，访问端口确认服务可用才交付。
5. 排错路径：看日志（docker logs）、进容器检查、查端口占用和卷挂载，逐项排查。
6. 镜像瘦身：多阶段构建、.dockerignore、清理缓存，对比优化前后体积。
7. 命令速查和配置说明存 `workspace/code/docker-notes.md`，方便日后维护。

执行细节：
- 依赖层放前面，代码改动不重装依赖。
- 容器内不用 root 运行，安全底线。
- 数据放 volume，容器删了数据还在。
- 镜像打版本标签，不只用 latest。
- .env 不进仓库，示例文件用 .env.example。
- 日志输出到标准输出，不写容器内文件。

## 示例
用户：把我的 Python 小网站做成 Docker，带 MySQL。
ola：给你两件套：
Dockerfile：python:3.12-slim 基础镜像，先拷 requirements 装依赖（利用缓存），再拷代码，非 root 用户运行，暴露 8000 端口。
docker-compose.yml：web 服务+mysql:8 服务，数据库密码放 .env，数据卷持久化，web 等数据库健康检查通过再启动。
我已实际构建启动验证，浏览器访问 localhost:8000 正常，镜像 180MB。
文件在项目根目录，常用命令速查存 workspace/code/docker-notes.md。提醒：.env 已加进 .gitignore，别提交密码。

## 注意
- 生产部署前提醒备份数据和验证回滚。
- 镜像来源用官方或可信仓库，防供应链风险。
- 不把密钥写进镜像层。
