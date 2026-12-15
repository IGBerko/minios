```python
import platform
import os
from datetime import datetime


def main(args, stdin, os_api):
    nodes = getattr(os_api.vfs, "data", {}).get("nodes", {})
    processes = os_api.processes.list()

    disk_path = "minios_disk.img"
    disk_exists = os.path.exists(disk_path)

    width = 46

    lines = [
        "",
        "  __  __ _       _  ___  ____  ",
        " |  \\/  (_)_ __ (_)/ _ \\/ ___| ",
        " | |\\/| | | '_ \\| | | | \\___ \\ ",
        " | |  | | | | | | | |_| |___) |",
        " |_|  |_|_|_| |_|_|\\___/|____/ ",
        "",
        " MiniOS System Information",
        " " + "─" * (width - 2),
        f" OS       : MiniOS",
        f" Host     : {platform.node()}",
        f" Platform : {platform.system()} {platform.release()}",
        f" Python   : {platform.python_version()}",
        f" User     : {os_api.user}",
        f" VFS      : {len(nodes)} nodes",
        f" Processes: {len(processes)}",
        f" Disk     : {'Available' if disk_exists else 'Not found'}",
        f" Time     : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        " " + "─" * (width - 2),
        " Itry / MiniOS",
        ""
    ]

    return "\n".join(lines)
```
