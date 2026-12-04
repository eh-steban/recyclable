# Unified Development Container
# Contains: Node.js and Python
# Includes: Claude Code CLI + persistent auth

FROM ubuntu:26.04

ENV DEBIAN_FRONTEND=noninteractive
# The base image sets no locale; without one, less shows UTF-8 text such
# as em dashes as raw bytes (<E2><80><94>) in git output.
ENV LANG=C.UTF-8

# Install common build tools and dependencies
RUN apt-get update && apt-get install -y \
    build-essential \
    curl \
    wget \
    git \
    ca-certificates \
    software-properties-common \
    pkg-config \
    libssl-dev \
    && rm -rf /var/lib/apt/lists/*

# === Node.js (customize version as needed) ===
RUN curl -fsSL https://deb.nodesource.com/setup_26.x | bash - \
    && apt-get install -y nodejs \
    && rm -rf /var/lib/apt/lists/*

# === Python ===
# uv pin matches backend/Dockerfile; bump both together.
COPY --from=ghcr.io/astral-sh/uv:0.13.11 /uv /uvx /usr/local/bin/

# === Create development user ===
# Use UID 1000 to match typical host user (avoids permission issues with mounted volumes).
# Ubuntu images since 23.04 ship an "ubuntu" user holding UID 1000; remove it first.
RUN userdel -r ubuntu \
    && useradd -m -u 1000 -s /bin/bash lifted \
    && mkdir -p /home/lifted/.local/bin \
    && mkdir -p /home/lifted/.claude \
    && touch /home/lifted/.bashrc \
    && touch /home/lifted/.bash_history \
    && chown -R lifted:lifted /home/lifted

# Switch to user for remaining setup
USER lifted
WORKDIR /workspaces/recyclable

# === Language tool setup (as user) ===
ENV PATH="/home/lifted/.local/bin:${PATH}"
RUN uv python install 3.15 --default

# npm global prefix (must be set before npm install)
ENV npm_config_prefix=/home/lifted/.local
RUN npm install -g typescript-language-server typescript

# === Claude Code CLI (as non-root user) ===
RUN curl -fsSL https://claude.ai/install.sh | bash

# Verification
RUN echo "Node: $(node --version)" \
    && echo "npm: $(npm --version)" \
    && echo "Python: $(python3 --version)" \
    && echo "uv: $(uv --version)"

CMD ["/bin/bash"]
