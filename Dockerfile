FROM ghcr.io/berriai/litellm:main-stable

# 安装自定义扩展所需的额外依赖
RUN pip install asyncpg redis
