"""兼容 Linux 服务管理入口：python3 linux_service.py。"""
import sys
from archive_app.runtime.linux_service import main

if __name__ == '__main__':
    sys.exit(main())
