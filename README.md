# macOS Optimizer & Cleaner

A powerful, comprehensive CLI tool designed to optimize, clean, and maintain your Mac's performance. It automates common maintenance tasks, reclaims disk space, and provides deep insights into system health.

## 🚀 Features

- **Junk Cleanup**: Removes temporary files, log files, caches, and trash.
- **Deep Scan**: Analyzes hidden caches, broken symlinks, orphaned preferences, and unneeded localization files.
- **System Optimization**: Flushes DNS, purges inactive RAM, and clears font caches.
- **Health Check**: Monitors battery health, disk status, CPU/Memory load, and thermal state.
- **Software Repair**: Fixes Spotlight issues, resets Launch Services, and identifies Homebrew health problems.
- **Large File Finder**: Identifies massive files taking up valuable storage space.
- **Startup Analysis**: Lists agents and daemons that run automatically at boot.
- **Peak Optimization**: A "one-click" high-level performance tune-up.

## 🛠 Prerequisites

- **macOS**: This tool is designed exclusively for Darwin-based systems.
- **Python 3.x**: Ensure Python is installed on your system.
- **Rich (Optional)**: For a prettier UI with tables and progress bars.
  ```bash
  pip install rich
  ```

## 💻 Usage

Run the script from your terminal using various flags to perform specific tasks.

### Basic Commands

| Command | Description |
| :--- | :--- |
| `python mac_optimizer.py --scan` | Scan for potential junk files without deleting. |
| `python mac_optimizer.py --clean` | Perform a standard cleanup of user caches and logs. |
| `python mac_optimizer.py --optimize`| Run system-level performance optimizations. |
| `python mac_optimizer.py --health` | Display a full system health report. |

### Advanced Options

- **Deep Scan**: `python mac_optimizer.py --scan --exhaustive`
- **Exhaustive Clean**: `python mac_optimizer.py --clean --exhaustive`
- **Find Large Files**: `python mac_optimizer.py --deep`
- **Repair Issues**: `python mac_optimizer.py --fix`
- **Peak Performance**: `python mac_optimizer.py --peak` (Note: Requires sudo/restart)

### 🛡 Safety First

Use the `--dry-run` flag to see exactly what would happen without making any changes:
```bash
python mac_optimizer.py --clean --exhaustive --dry-run
```

## ⚠️ Disclaimer

This tool performs system operations including file deletion and service restarts. While it aims for safety by using the macOS Trash for certain operations, it is recommended to have a Time Machine backup before running major cleanup tasks.

---

*Keep your Mac running like new.*
