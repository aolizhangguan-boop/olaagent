# olaagent Docker 镜像：Python 3.12 + Node.js 双运行时都在镜像里，
# 程序优先用 Python 版（olaagent/agent.py），Node 版（node/agent.js）也在。
#
# ⚠️ 重要前提（程序侧待支持，见 packaging/README.md）：
#    olaagent 默认只监听 127.0.0.1。在容器里必须监听 0.0.0.0，
#    宿主机映射的端口才连得进来；但「0.0.0.0」只暴露在容器网络内，
#    docker-compose.yml 把宿主机端口只绑 127.0.0.1，对外仍不开放。
#    本 Dockerfile 用 OLA_HOST=0.0.0.0 占位——程序已支持读取 OLA_HOST（默认 127.0.0.1）
#    环境变量后才真正生效；程序不支持时容器能启动、健康检查能过，
#    但宿主机访问 http://127.0.0.1:8765 会连不上。
#
# ⚠️ 构建前检查：COPY 会把 olaagent/ 整个拷进镜像。若本地 olaagent/ 里有
#    config.json（API Key）、data/ 等私人数据，会被打进镜像层。
#    构建前请确认目录干净（或后续补 .dockerignore，本次未新建该文件）。
FROM python:3.12-slim

# Node.js 作为第二运行时（Debian 仓库版本，满足 Node 16+ 要求）；
# ca-certificates 供程序抓网页 / 调模型 API 用。
RUN apt-get update \
    && apt-get install -y --no-install-recommends nodejs ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 只拷程序本体：Python 版与 Node 版。零第三方依赖，无需 pip/npm install。
COPY olaagent/ ./olaagent/
COPY node/ ./node/
# 技能与插件生态：技能库/市场索引/内置插件/开发者文档
COPY skills-library/ ./skills-library/
COPY registry/ ./registry/
COPY plugins/ ./plugins/
COPY docs/ ./docs/

# OLA_HOST：见文件头说明，程序已支持（容器内绑 0.0.0.0，宿主机仍只绑 127.0.0.1）。
# OLA_PORT / OLA_NO_BROWSER：与桌面端启动服务时用的环境变量一致。
ENV OLA_HOST=0.0.0.0 \
    OLA_PORT=8765 \
    OLA_NO_BROWSER=1 \
    PYTHONUNBUFFERED=1

# 非 root 运行；数据目录归 ola 用户，方便 compose 的 named volume 挂载后可写。
RUN useradd --create-home --uid 10001 ola \
    && mkdir -p /app/olaagent/data /app/olaagent/workspace \
    && chown -R ola:ola /app
USER ola

EXPOSE 8765

# 健康检查走容器内回环地址；注意它通过不代表宿主机端口已通（见 OLA_HOST 说明）。
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/health', timeout=3)" || exit 1

# 前台启动本地服务（仪表盘 http://127.0.0.1:8765，经 compose 端口映射访问）。
# 首次使用需先配置：docker compose run --rm olaagent python olaagent/agent.py setup
CMD ["python", "olaagent/agent.py", "start"]
