#!/usr/bin/env python3
"""Manage BAM plugin catalog without starting any audio effect or changing routes."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import plugins


def main():
    parser = argparse.ArgumentParser(description="BAM plugins Linux — catálogo sem DSP ativo")
    sub = parser.add_subparsers(dest="action", required=True)
    folder = sub.add_parser("folder")
    folder.add_argument("directory")
    sub.add_parser("list")
    sub.add_parser("status")
    add = sub.add_parser("add")
    add.add_argument("channel")
    add.add_argument("plugin_id")
    remove = sub.add_parser("remove")
    remove.add_argument("channel")
    remove.add_argument("index", type=int)
    bypass = sub.add_parser("bypass")
    bypass.add_argument("channel")
    bypass.add_argument("index", type=int)
    save = sub.add_parser("save-preset")
    save.add_argument("channel")
    save.add_argument("name")
    load = sub.add_parser("load-preset")
    load.add_argument("channel")
    load.add_argument("name")
    args = parser.parse_args()
    try:
        if args.action == "folder":
            value = {"folder": plugins.set_folder(args.directory)}
        elif args.action == "list":
            value = plugins.scan()
        elif args.action == "add":
            value = plugins.add(args.channel, args.plugin_id)
        elif args.action == "remove":
            value = plugins.remove(args.channel, args.index)
        elif args.action == "bypass":
            value = plugins.bypass(args.channel, args.index, True)
        elif args.action == "save-preset":
            plugins.save_preset(args.channel, args.name)
            value = {"saved": args.name}
        elif args.action == "load-preset":
            value = plugins.load_preset(args.channel, args.name)
        else:
            value = plugins.status()
        print(json.dumps(value, ensure_ascii=False, indent=2))
        return 0
    except (plugins.PluginError, OSError, ValueError, TypeError) as exc:
        print("BAM plugins:", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
