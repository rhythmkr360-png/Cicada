#!/usr/bin/env python3
"""Cicada's primary CLI; use the same reference compiler as the legacy entry."""
import sys

from niral import main

if __name__ == '__main__':
    if len(sys.argv)>1 and sys.argv[1]=='wasm':
        from wasm_backend import main as wasm_main
        sys.exit(wasm_main(sys.argv[2:]))
    sys.exit(main(language_name='Cicada'))
