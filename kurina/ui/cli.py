from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from kurina import __version__
from kurina.adapters import EngineAdapter
from kurina.services import LifecycleService
from kurina.storage import app_support_root, default_database


def _red(text: str) -> str:
    return f"\033[31m{text}\033[0m"


def _banner() -> None:
    print("=" * 74)
    print(f" KURINA v{__version__} — media library quality + normalisation")
    print(" Understand before acting. Original media is preserved by normal processing.")
    print("=" * 74)


def _reports(engine: EngineAdapter) -> None:
    while True:
        print("\nREPORTS")
        print("  1 — Series overview")
        print("  2 — Processing & assessment history")
        print("  3 — Open persistent Reports folder")
        print("  4 — Back")
        choice = input("\nChoose: ").strip()
        if choice == "1":
            rows = default_database().series_rows()
            if not rows:
                print("No series are registered yet.")
                continue
            print("\nSERIES")
            for row in rows:
                print(f"  • {row['display_name']} — {row['episode_order_label']}")
            print("\nEpisode order is a representation policy; Kurina keeps stable TVDB episode identity underneath it.")
        elif choice == "2":
            engine.reports()
        elif choice == "3":
            target = app_support_root() / "Reports"
            target.mkdir(parents=True, exist_ok=True)
            if sys.platform == "darwin" and shutil.which("open"):
                subprocess.run(["open", str(target)])
            else:
                print(target)
        elif choice == "4" or not choice:
            return
        else:
            print("Invalid selection.")


def run() -> int:
    engine = EngineAdapter()
    lifecycle = LifecycleService(engine)
    _banner()
    messages = engine.initialise()
    lifecycle.bootstrap_series_registry()
    if messages:
        print("\nPersistent data migration:")
        for message in messages:
            print(f"  ✓ {message}")
    print(f"Kurina memory: {default_database().path}")

    while True:
        print("\nMain menu:")
        print("  1 — Remux              Prepare downloaded/source media")
        print("  2 — Assess             Check a file, batch, season or library")
        print("  3 — Reports            Assessments and processing history")
        print("  4 — Settings           Metadata, episode order, output and naming")
        print("  5 — Recover            Identify orphan/incomplete episodes (read-only)")
        print("  6 — Exit")
        choice = input("\nChoose: ").strip()
        try:
            if choice == "1":
                target = engine.choose_folder("Choose the downloaded/source folder you want Kurina to make library-ready.")
                if target is not None:
                    print("Session verdict:", lifecycle.remux(target).verdict)
            elif choice == "2":
                target = engine.choose_folder("Choose the library, season or media batch you want Kurina to check.")
                if target is None:
                    continue
                scope_type, scope_season = engine.choose_scope(target)
                if scope_type is None:
                    continue
                scope_choice = f"season:{scope_season}" if scope_type == "season" and scope_season is not None else scope_type
                print("Session verdict:", lifecycle.assess(target, scope_choice, scope_season).verdict)
            elif choice == "3":
                _reports(engine)
            elif choice == "4":
                engine.settings()
            elif choice == "5":
                target = engine.choose_folder("Choose the folder containing the strange/incomplete episode files Kurina should identify.")
                if target is not None:
                    print("Session verdict:", lifecycle.recover(target).verdict)
            elif choice == "6" or not choice:
                return 0
            else:
                print("Invalid selection.")
        except Exception as exc:
            print(_red(f"\n⚠ Kurina workflow error: {type(exc).__name__}: {exc}"))
            print("The current operation stopped safely; source media was not intentionally overwritten.")
