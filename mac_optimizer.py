import os
import shutil
import subprocess
import getpass
import platform
import argparse
from pathlib import Path

# Try to import rich for better UI, fallback to standard print
try:
    from rich.console import Console
    from rich.table import Table
    from rich.progress import Progress
    from rich.panel import Panel
    console = Console()
    HAS_RICH = True
except ImportError:
    HAS_RICH = False

def print_status(message, style="bold blue"):
    if HAS_RICH:
        console.print(message, style=style)
    else:
        print(message)

def get_dir_size(path):
    total = 0
    try:
        for entry in os.scandir(path):
            if entry.is_file():
                total += entry.stat().st_size
            elif entry.is_dir():
                total += get_dir_size(entry.path)
    except (PermissionError, FileNotFoundError):
        pass
    return total

def format_size(size):
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size < 1024.0:
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} PB"

def send_to_trash(path):
    """Safely move a file or directory to the macOS Trash using AppleScript."""
    if not os.path.exists(path):
        return
    
    script = f'tell application "Finder" to delete POSIX file "{os.path.abspath(path)}"'
    try:
        subprocess.run(["osascript", "-e", script], capture_output=True, check=True)
        return True
    except subprocess.CalledProcessError:
        return False

class DeepScanner:
    def __init__(self, home_dir):
        self.home = home_dir

    def scan_broken_symlinks(self):
        broken = []
        search_paths = [self.home, "/usr/local/bin"]
        for p in search_paths:
            if not os.path.exists(p): continue
            try:
                for root, dirs, files in os.walk(p):
                    if root.count(os.sep) - self.home.count(os.sep) > 3:
                        dirs[:] = []
                        continue
                    for name in dirs + files:
                        fp = os.path.join(root, name)
                        if os.path.islink(fp) and not os.path.exists(fp):
                            broken.append(fp)
            except: continue
        return broken

    def scan_orphaned_preferences(self):
        orphaned = []
        pref_dir = os.path.join(self.home, "Library/Preferences")
        if not os.path.exists(pref_dir): return []
        
        apps = {p.stem.lower() for p in Path("/Applications").glob("*.app")}
        apps.update({p.stem.lower() for p in Path(os.path.join(self.home, "Applications")).glob("*.app")})
        
        try:
            for plist in os.listdir(pref_dir):
                if plist.endswith(".plist"):
                    name = plist[:-6].lower()
                    parts = name.split('.')
                    found = False
                    for part in parts:
                        if part in apps:
                            found = True
                            break
                    if not found and len(parts) > 1:
                        orphaned.append(os.path.join(pref_dir, plist))
        except: pass
        return orphaned

    def scan_hidden_caches(self):
        results = []
        app_support = os.path.join(self.home, "Library/Application Support")
        cache_names = {"Cache", "Caches", "GPUCache", "Service Worker", "CrashPad", "Logs"}
        
        if not os.path.exists(app_support): return []
        
        try:
            for app_dir in os.listdir(app_support):
                full_app_path = os.path.join(app_support, app_dir)
                if os.path.isdir(full_app_path):
                    for sub in os.listdir(full_app_path):
                        if sub in cache_names:
                            sub_path = os.path.join(full_app_path, sub)
                            if os.path.isdir(sub_path):
                                size = get_dir_size(sub_path)
                                if size > 0:
                                    results.append((f"App Support: {app_dir}/{sub}", sub_path, size))
        except: pass
        return results

    def scan_extra_localizations(self):
        extra = []
        apps_to_scan = list(Path("/Applications").glob("*.app"))
        for app in apps_to_scan[:50]:
            try:
                resources = app / "Contents/Resources"
                if resources.exists():
                    for lproj in resources.glob("*.lproj"):
                        if lproj.name not in {"en.lproj", "Base.lproj", "English.lproj"}:
                            extra.append(str(lproj))
            except: continue
        return extra

class MacOptimizer:
    def __init__(self, dry_run=False):
        self.dry_run = dry_run
        self.user = getpass.getuser()
        self.home = str(Path.home())
        
        self.clean_paths = {
            "User Caches": f"{self.home}/Library/Caches",
            "User Logs": f"{self.home}/Library/Logs",
            "Trash": f"{self.home}/.Trash",
            "Mail Downloads": f"{self.home}/Library/Containers/com.apple.mail/Data/Library/Mail Downloads",
            "Xcode Derived Data": f"{self.home}/Library/Developer/Xcode/DerivedData",
            "npm Cache": f"{self.home}/.npm/_cacache",
            "Homebrew Cache": f"{self.home}/Library/Caches/Homebrew",
            "QuickLook Caches": "/private/var/folders/../C/com.apple.QuickLook.thumbnailcache", # Generic target
            "System Logs": "/Library/Logs",
            "System Caches": "/Library/Caches"
        }
        
        self.startup_paths = [
            f"{self.home}/Library/LaunchAgents",
            "/Library/LaunchAgents",
            "/Library/LaunchDaemons"
        ]

    def calculate_score(self, junk_size):
        score = 10.0
        
        # 1. Penalty for Junk (Max -4)
        # 5GB junk = -1 point
        junk_gb = junk_size / (1024**3)
        junk_penalty = min(4.0, junk_gb / 5.0)
        score -= junk_penalty
        
        # 2. Penalty for Disk Space (Max -3)
        try:
            stat = os.statvfs('/')
            free_gb = (stat.f_bavail * stat.f_frsize) / (1024**3)
            if free_gb < 10:
                score -= 3.0
            elif free_gb < 20:
                score -= 2.0
            elif free_gb < 50:
                score -= 1.0
        except:
            pass
            
        # 3. Penalty for Load (Max -2)
        try:
            load = os.getloadavg()[0]
            if load > 5.0:
                score -= 2.0
            elif load > 2.0:
                score -= 1.0
        except:
            pass
            
        return max(0.0, score)

    def scan(self, exhaustive=False):
        print_status("\n[bold green]Scanning for junk files...[/]")
        results = []
        total_junk = 0
        
        for name, path in self.clean_paths.items():
            if os.path.exists(path):
                size = get_dir_size(path)
                results.append((name, path, size))
                total_junk += size
        
        extra_junk = []
        if exhaustive:
            print_status("[dim]Deep Scan: Analyzing hidden caches, broken files, and regional data...[/]")
            deep = DeepScanner(self.home)
            
            # 1. Hidden Caches
            hidden_caches = deep.scan_hidden_caches()
            extra_junk.extend(hidden_caches)
            
            # 2. Broken Symlinks
            broken = deep.scan_broken_symlinks()
            if broken:
                extra_junk.append((f"Broken Symlinks ({len(broken)} items)", None, 0))
            
            # 3. Orphaned Plists
            orphaned = deep.scan_orphaned_preferences()
            if orphaned:
                extra_junk.append((f"Orphaned Plists ({len(orphaned)} items)", None, 0))
                
            # 4. Localization
            locs = deep.scan_extra_localizations()
            if locs:
                extra_junk.append((f"Unneeded Localizations ({len(locs)} items)", None, 0))

        total_junk += sum(r[2] for r in extra_junk if r[1] is not None)
        all_results = results + extra_junk

        if HAS_RICH:
            table = Table(title="Exhaustive Scan Results" if exhaustive else "Scan Results")
            table.add_column("Category", style="cyan")
            table.add_column("Path", style="magenta")
            table.add_column("Size", justify="right", style="green")
            
            for name, path, size in all_results:
                table.add_row(name, path if path else "N/A", format_size(size) if size > 0 else "0.00 B")
            
            console.print(table)
            console.print(f"\n[bold yellow]Total potential space to reclaim: {format_size(total_junk)}[/]")
        else:
            for name, path, size in all_results:
                print(f"{name}: {format_size(size) if size > 0 else 'N/A'}")
            print(f"\nTotal potential space: {format_size(total_junk)}")
            
        system_score = self.calculate_score(total_junk)
        color = "green" if system_score > 8 else "yellow" if system_score > 5 else "red"
        print_status(f"\n[bold {color}]>>> System Health Score: {system_score:.1f}/10 <<<[/]", style=f"bold {color}")
        
        if system_score < 7:
            print_status("Recommendation: Run --clean and/or --optimize to improve performance.", style="italic dim")
            
        return total_junk, all_results

    def clean(self, exhaustive=False):
        if self.dry_run:
            print_status("[yellow]Dry run: No files will be deleted.[/]")
            self.scan(exhaustive=exhaustive)
            return

        print_status("\n[bold red]Starting deep clean...[/]")
        _, results = self.scan(exhaustive=exhaustive)
        is_root = os.getuid() == 0
        deep = DeepScanner(self.home)
        
        for name, path, size in results:
            if path is None:
                # Handle batch items
                try:
                    if "Broken Symlinks" in name:
                        for link in deep.scan_broken_symlinks():
                            os.unlink(link)
                            print_status(f"  [dim]Removed broken link: {link}[/]", style="green")
                    elif "Orphaned Plists" in name:
                        for plist in deep.scan_orphaned_preferences():
                            if send_to_trash(plist):
                                print_status(f"  [dim]Moved to Trash: {plist}[/]", style="green")
                            else:
                                print_status(f"  [dim]Failed to trash: {plist}[/]", style="yellow")
                    elif "Unneeded Localizations" in name:
                        for loc in deep.scan_extra_localizations():
                            if send_to_trash(loc):
                                print_status(f"  [dim]Moved to Trash: {loc}[/]", style="green")
                            else:
                                print_status(f"  [dim]Failed to trash: {loc}[/]", style="yellow")
                except: pass
                continue

            if os.path.exists(path):
                try:
                    can_clean = is_root or path.startswith(self.home)
                    
                    if can_clean:
                        print_status(f"Cleaning {name}...", style="blue")
                        for item in os.listdir(path):
                            item_path = os.path.join(path, item)
                            try:
                                if os.path.isfile(item_path) or os.path.islink(item_path):
                                    os.unlink(item_path)
                                elif os.path.isdir(item_path):
                                    shutil.rmtree(item_path)
                            except Exception as e:
                                print_status(f"  [dim]Could not remove {item}: {e}[/]", style="yellow")
                        print_status(f"Finished {name}.", style="green")
                    else:
                        print_status(f"Skipping {name} (Requires sudo for system paths)", style="yellow")
                except Exception as e:
                    print_status(f"Error accessing {name}: {e}", style="red")
        
        # Also clean standard paths with send_to_trash
        if not exhaustive:
             for name, path in self.clean_paths.items():
                if os.path.exists(path) and path.startswith(self.home):
                    print_status(f"Moving {name} contents to Trash...", style="blue")
                    for item in os.listdir(path):
                        send_to_trash(os.path.join(path, item))

    def optimize_system(self):
        print_status("\n[bold magenta]Running System Optimizations...[/]")
        
        is_root = os.getuid() == 0
        s = "" if is_root else "sudo "
        
        commands = [
            ("Flushing DNS Cache", f"{s}/usr/bin/dscacheutil -flushcache; {s}/usr/bin/killall -HUP mDNSResponder"),
            ("Purging Inactive RAM", f"{s}/usr/sbin/purge"),
            ("Clearing Font Caches", f"{s}/usr/bin/atsutil databases -removeUser")
        ]
        
        for desc, cmd in commands:
            print_status(f"Executing: {desc}")
            if not self.dry_run:
                try:
                    subprocess.run(cmd, shell=True, check=True, capture_output=True)
                except subprocess.CalledProcessError as e:
                    error_msg = e.stderr.decode() if e.stderr else "Unknown error"
                    print_status(f"Failed to run: {desc}\nError: {error_msg.strip()}", style="red")

    def deep_scan_large_files(self, min_size_mb=500):
        print_status(f"\n[bold cyan]Scanning for files larger than {min_size_mb}MB in home directory...[/]")
        min_size = min_size_mb * 1024 * 1024
        large_files = []
        
        for root, dirs, files in os.walk(self.home):
            for file in files:
                try:
                    fp = os.path.join(root, file)
                    size = os.path.getsize(fp)
                    if size > min_size:
                        large_files.append((fp, size))
                except (PermissionError, FileNotFoundError):
                    continue
        
        large_files.sort(key=lambda x: x[1], reverse=True)
        
        if HAS_RICH:
            table = Table(title="Large Files")
            table.add_column("File Path", style="dim")
            table.add_column("Size", justify="right", style="bold red")
            for fp, size in large_files[:20]: # Show top 20
                table.add_row(fp, format_size(size))
            console.print(table)
        else:
            for fp, size in large_files[:20]:
                print(f"{format_size(size)} - {fp}")

    def analyze_startup_items(self):
        print_status("\n[bold yellow]Analyzing Startup Items...[/]")
        all_items = []
        for path in self.startup_paths:
            if os.path.exists(path):
                files = os.listdir(path)
                for f in files:
                    all_items.append((f, path))
        
        if HAS_RICH:
            table = Table(title="Launch Agents & Daemons")
            table.add_column("Service Label", style="cyan")
            table.add_column("Location", style="dim")
            for label, loc in all_items:
                table.add_row(label, loc)
            console.print(table)
        else:
            for label, loc in all_items:
                print(f"{label} in {loc}")
        
        print_status("\n[italic]Note: These services run automatically. Consider disabling those you don't recognize to save CPU/RAM.[/]")

    def peak_optimize(self):
        print_status("\n[bold reverse red]!!! PEAK LEVEL OPTIMIZATION ACTIVATED !!![/]", style="bold red")
        
        # 1. Clean everything
        self.clean()
        
        # 2. Advanced Purge
        print_status("Executing Advanced RAM Purge...")
        subprocess.run("sudo purge", shell=True)
        
        # 3. Brew Cleanup
        print_status("Cleaning Homebrew artifacts...")
        subprocess.run("brew cleanup -s", shell=True)
        
        # 4. Performance pmset
        print_status("Tuning Power Management for Performance...")
        # Disable sleep when plugged in, disable standby
        cmds = [
            "sudo pmset -a standby 0",
            "sudo pmset -a autopoweroff 0",
            "sudo pmset -c sleep 0" # Never sleep on AC
        ]
        for cmd in cmds:
            subprocess.run(cmd, shell=True)

        # 5. Clear Icon Services Cache
        print_status("Clearing Icon Services Cache...")
        subprocess.run("sudo find /private/var/folders/ -name 'com.apple.iconservices' -exec rm -rf {} +", shell=True)
        
        # 6. Maintenance
        self.optimize_system()
        
        print_status("\n[bold green]Optimization Complete! For maximum effect, please restart your Mac.[/]")

    def health_check(self):
        print_status("\n[bold cyan]Performing System Health Check...[/]")
        
        # 1. Battery Health
        print_status("\n[bold]Checking Battery Health...[/]")
        try:
            batt_info = subprocess.check_output("pmset -g batt", shell=True).decode()
            print_status(batt_info.strip(), style="dim")
            
            # Deeper battery info
            power_info = subprocess.check_output("system_profiler SPPowerDataType", shell=True).decode()
            for line in power_info.split('\n'):
                if any(x in line for x in ["Cycle Count", "Condition", "Maximum Capacity", "Health Information"]):
                    print_status(line.strip(), style="green")
        except Exception as e:
            print_status("Could not retrieve battery info.", style="red")

        # 2. Disk Health
        print_status("\n[bold]Checking Disk Health...[/]")
        try:
            disk_info = subprocess.check_output("df -h /", shell=True).decode().split('\n')[1]
            parts = disk_info.split()
            print_status(f"Main Drive: {parts[1]} Total, {parts[2]} Used, {parts[3]} Available ({parts[4]} usage)", style="cyan")
            
            # SMART Status
            smart_info = subprocess.check_output("diskutil info / | grep SMART", shell=True).decode()
            print_status(f"SMART Status: {smart_info.strip()}", style="green" if "Verified" in smart_info else "yellow")
        except Exception as e:
            print_status("Could not retrieve disk health.", style="red")

        # 3. CPU & Memory Load
        print_status("\n[bold]Checking System Load...[/]")
        try:
            load = os.getloadavg()
            print_status(f"CPU Load Average (1, 5, 15 min): {load[0]}, {load[1]}, {load[2]}", style="magenta")
            
            vm_stat = subprocess.check_output("vm_stat", shell=True).decode()
            # Simple heuristic for memory pressure
            if "pageout" in vm_stat:
                print_status("System is using swap space (indicates RAM pressure).", style="yellow")
        except Exception as e:
            pass

        # 4. Thermal State
        print_status("\n[bold]Checking Thermal State...[/]")
        try:
            thermal = subprocess.check_output("pmset -g thermal", shell=True).decode()
            print_status(thermal.strip(), style="green" if "Not Observed" in thermal else "red")
        except Exception as e:
            pass
        
        print_status("\n[bold blue]Health Check Complete![/]")

    def repair_software_issues(self):
        print_status("\n[bold red]Attempting to Repair Software Health Issues...[/]")
        
        repairs = [
            ("Rebuilding Spotlight Index", "sudo mdutil -E /"),
            ("Resetting Launch Services (Fixes icons/associations)", 
             "/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -kill -r -domain local -domain system -domain user"),
            ("Repairing Homebrew Health", "brew doctor"),
            ("Clearing Corrupt Font Caches", "sudo atsutil databases -remove"),
            ("Cleaning Broken Symlinks in Home", f"find {self.home} -xtype l -delete")
        ]
        
        for desc, cmd in repairs:
            print_status(f"Action: {desc}...", style="bold yellow")
            if not self.dry_run:
                try:
                    # Some commands might take time, use subprocess with a message
                    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
                    if result.returncode == 0:
                        print_status(f"SUCCESS: {desc}", style="green")
                    else:
                        print_status(f"INFO/WARNING: {desc} reported: {result.stderr.strip()}", style="dim")
                except Exception as e:
                    print_status(f"FAILED: {desc} - {e}", style="red")
            else:
                print_status(f"[DRY-RUN] Would execute: {cmd}", style="dim")

        # Note about diskutil resetUserPermissions
        print_status("\n[bold cyan]Additional Suggested Action:[/]")
        print_status("To reset home directory permissions, run: 'diskutil resetUserPermissions / `id -u` '", style="italic")
        
        print_status("\n[bold green]Software Repair Process Finished![/]")

def main():
    parser = argparse.ArgumentParser(description="Deep macOS Cleaner & Optimizer")
    parser.add_argument("--scan", action="store_true", help="Scan for junk files")
    parser.add_argument("--clean", action="store_true", help="Clean junk files")
    parser.add_argument("--optimize", action="store_true", help="Run system optimizations")
    parser.add_argument("--deep", action="store_true", help="Scan for large files")
    parser.add_argument("--startup", action="store_true", help="Analyze startup items")
    parser.add_argument("--peak", action="store_true", help="Run ALL optimizations at peak level")
    parser.add_argument("--health", action="store_true", help="Perform a full system health check")
    parser.add_argument("--fix", action="store_true", help="Repair common software health issues")
    parser.add_argument("--exhaustive", action="store_true", help="Perform deep exhaustive scan/clean")
    parser.add_argument("--dry-run", action="store_true", help="Do not delete anything")
    
    args = parser.parse_args()
    
    if platform.system() != "Darwin":
        print("This script is designed for macOS only.")
        return

    optimizer = MacOptimizer(dry_run=args.dry_run)
    
    if args.scan:
        optimizer.scan(exhaustive=args.exhaustive)
    
    if args.clean:
        optimizer.clean(exhaustive=args.exhaustive)
        
    if args.optimize:
        optimizer.optimize_system()
        
    if args.deep:
        optimizer.deep_scan_large_files()
    
    if args.startup:
        optimizer.analyze_startup_items()
        
    if args.peak:
        optimizer.peak_optimize()
        
    if args.health:
        optimizer.health_check()
    
    if args.fix:
        optimizer.repair_software_issues()
        
    if not any(vars(args).values()):
        parser.print_help()

if __name__ == "__main__":
    main()
