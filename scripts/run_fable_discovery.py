#!/usr/bin/env python3
"""Run only fable on the shared ARC-AGI-2 discovery experiment."""
from run_spontaneous_discovery import main

if __name__ == '__main__':
    main(fixed_model='fable')
