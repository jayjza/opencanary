import argparse
import os
import shutil
import signal
import subprocess
import sys
from importlib.resources import as_file, files
from pathlib import Path

from opencanary import __version__

PIDFILE = Path("/var/run/opencanary.pid")
CONFIG_DIR = Path("/etc/opencanaryd")
CONFIG_NAME = "opencanary.conf"


def _resource_path(name: str):
    return as_file(files("opencanary").joinpath(name))


def _python_twistd_command():
    return [sys.executable, "-m", "twisted.scripts.twistd"]


def _run_command(argv: list[str], require_root: bool = False) -> int:
    if require_root and os.geteuid() != 0:
        argv = ["sudo", "-E", *argv]

    completed = subprocess.run(argv, check=False)
    return completed.returncode


def _read_pid() -> int:
    return int(PIDFILE.read_text().strip())


def _warn_drop_privileges(args: argparse.Namespace) -> None:
    if args.uid is None or args.gid is None:
        print(
            "WARNING: OpenCanary will not drop root user or group privileges after launching. "
            "Set both --uid=nobody and --gid=nogroup (or another low privilege user/group) "
            "to silence this warning.",
            file=sys.stderr,
        )


def _twistd_flags(args: argparse.Namespace) -> list[str]:
    flags: list[str] = []
    if args.uid is not None:
        flags.append(f"--uid={args.uid}")
    if args.gid is not None:
        flags.append(f"--gid={args.gid}")
    return flags


def _start(args: argparse.Namespace, nodaemon: bool) -> int:
    _warn_drop_privileges(args)
    with _resource_path("opencanary.tac") as tac_path:
        command = _python_twistd_command()
        if nodaemon:
            command.extend(["-noy", str(tac_path), "--pidfile", str(PIDFILE)])
        else:
            command.extend(
                [
                    "-y",
                    str(tac_path),
                    "--pidfile",
                    str(PIDFILE),
                    "--syslog",
                    "--prefix=opencanary",
                ]
            )
        command.extend(_twistd_flags(args))
        return _run_command(command, require_root=True)


def _copyconfig() -> int:
    destination = CONFIG_DIR / CONFIG_NAME
    if destination.exists():
        print(
            "A config file already exists at /etc/opencanaryd/opencanary.conf, please move it first"
        )
        return 1

    with _resource_path("data/settings.json") as default_config:
        if os.geteuid() != 0:
            mkdir_command = ["sudo", "-E", "mkdir", "-p", str(CONFIG_DIR)]
            copy_command = ["sudo", "-E", "cp", str(default_config), str(destination)]
            if subprocess.run(mkdir_command, check=False).returncode != 0:
                return 1
            if subprocess.run(copy_command, check=False).returncode != 0:
                return 1
        else:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copy(default_config, destination)

    print("[*] A sample config file is ready /etc/opencanaryd/opencanary.conf\n")
    print('[*] Edit your configuration, then launch with "opencanary --start"')
    return 0


def _usermodule() -> int:
    with _resource_path("data/settings-usermodule.json") as usermod_config:
        current_config = Path(CONFIG_NAME)
        if current_config.exists() and current_config.read_bytes() != Path(usermod_config).read_bytes():
            print("Backing up old config to ./opencanary.conf.old")
            shutil.copy(current_config, current_config.with_suffix(".conf.old"))

        shutil.copy(usermod_config, current_config)

    command = _python_twistd_command()
    with _resource_path("opencanary.tac") as tac_path:
        command.extend(["-noy", str(tac_path)])
        return _run_command(command, require_root=True)


def _stop() -> int:
    try:
        pid = _read_pid()
    except FileNotFoundError:
        print(f"PID file not found: {PIDFILE}", file=sys.stderr)
        return 1

    if os.geteuid() != 0:
        return _run_command(["kill", str(pid)], require_root=True)

    os.kill(pid, signal.SIGTERM)
    return 0


def _restart(args: argparse.Namespace) -> int:
    stop_code = _stop()
    if stop_code != 0:
        return stop_code
    return _start(args, nodaemon=False)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="opencanary", add_help=True)
    commands = parser.add_mutually_exclusive_group(required=True)
    commands.add_argument("--start", action="store_true", help="Starts the opencanary process")
    commands.add_argument("--dev", action="store_true", help="Run the opencanary process in the foreground")
    commands.add_argument("--stop", action="store_true", help="Stops the opencanary process")
    commands.add_argument("--restart", action="store_true", help="Restarts the opencanary process")
    commands.add_argument(
        "--usermodule",
        action="store_true",
        help="Run opencanary in foreground with only usermodules enabled",
    )
    commands.add_argument(
        "--copyconfig",
        action="store_true",
        help="Creates a default config file at /etc/opencanaryd/opencanary.conf",
    )
    commands.add_argument("--version", action="store_true", help="Displays the current opencanary version.")
    parser.add_argument("--uid", help="Specify a user or uid to drop privileges to")
    parser.add_argument("--gid", help="Specify a group or gid to drop privileges to")
    parser.add_argument(
        "--allow-run-as-root",
        action="store_true",
        help="Accepted for compatibility; privilege dropping is controlled by --uid and --gid.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.version:
        print(__version__)
        return 0
    if args.copyconfig:
        return _copyconfig()
    if args.usermodule:
        return _usermodule()
    if args.stop:
        return _stop()
    if args.restart:
        return _restart(args)
    if args.start:
        return _start(args, nodaemon=False)
    if args.dev:
        return _start(args, nodaemon=True)

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
