"""集中定义仓库资源路径，不依赖启动时的当前工作目录。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / 'web'
SCHEMAS = ROOT / 'schemas'
