"""Entry point: python anomaly.py <command> ... (see anomaly_loop/cli.py)."""
import io
import sys
from pathlib import Path


def run():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    if sys.argv[1:] == ['check', 'subagent-bash']:   # the hook: allow before any command module loads
        from anomaly_loop import subagent_gate
        text = subagent_gate.hook_text(sys.stdin)
        if text is None:
            return 0
        sys.stdin = io.StringIO(text)   # the input read once, passed on to the check
    if sys.argv[1:] == ['drain']:   # the hook: exit before cli or any heavy module loads when empty
        from anomaly_loop import pending
        if pending.fast_exit():
            return 0
    from anomaly_loop import cli
    sys.stdout.reconfigure(encoding='utf-8')
    return cli.main()


if __name__ == '__main__':
    sys.exit(run())
