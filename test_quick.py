#!/usr/bin/env python3
"""
Quick smoke test: one run of v3 (the default prompt) over the full test dataset.

It used to carry its own outdated copy of the prompt and test cases; it now
delegates to run_eval.py so there is a single source of truth.
"""

import sys

from run_eval import cli

if __name__ == "__main__":
    sys.exit(cli(["--versions", "v3", "--runs", "1"]))
