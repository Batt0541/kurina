#!/usr/bin/env python3
"""Compatibility entry point for Kurina v0.8.3-rc1.

The canonical product starts through the modular ``kurina`` package. This file
remains so older shortcuts/scripts continue to work during the strangler refactor.
"""
from kurina.ui import run

if __name__ == "__main__":
    raise SystemExit(run())
