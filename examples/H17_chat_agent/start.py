"""Start the compiled chat world with the E99 readiness and state lifecycle."""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from experiments.E99_virtual_world_with_agents.start import main

if __name__ == '__main__':
    os.environ.setdefault('COMPOSE_PROJECT_NAME', 'emuvista-h17')
    if '--output' not in sys.argv[1:] and not any(a.startswith('--output=') for a in sys.argv[1:]):
        sys.argv.extend(['--output', str(HERE / 'output')])
    main()
