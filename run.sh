#!/bin/bash
# 一键启动：创建虚拟环境（如没有）、安装依赖、启动服务
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
.venv/bin/pip install -q -r requirements.txt
.venv/bin/uvicorn app:app --host 127.0.0.1 --port 8000
