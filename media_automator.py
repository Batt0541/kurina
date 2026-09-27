#!/usr/bin/env python3
"""Compatibility entry point for Kurina v0.6.2.4.

The product now starts through the modular kurina package. This file remains so
older shortcuts/scripts do not break during the architecture transition.
"""
from kurina.ui import run

if __name__ == "__main__":
    raise SystemExit(run())
