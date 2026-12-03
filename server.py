"""兼容启动入口：python server.py [原有参数]。"""
import sys
from archive_app.server import main

if __name__ == '__main__':
    sys.exit(main())
