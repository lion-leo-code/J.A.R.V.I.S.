"""entry point: python -m jarvis (and jarvis.exe in the packaged app)"""

import sys

from jarvis import __version__


def _say(text: str) -> None:
    if sys.stdout is not None:  # the packaged app has no console, so there may be nowhere to print
        print(text)


def main() -> int:
    args = sys.argv[1:]
    if args and args[0] == "--skill-runner":
        # the packaged app runs skills by starting itself: no qt, no jarvis app, just the standalone runner
        import os

        from jarvis.skills import sandbox_runner

        for name in ("stdout", "stderr"):
            if getattr(sys, name) is None:
                setattr(sys, name, open(os.devnull, "w"))  # noqa: SIM115 - lives as long as the process
        sandbox_runner.main(args[1:5])
        return 0
    if "--version" in args:
        _say(f"jarvis {__version__}")
        return 0
    from jarvis.app import run

    return run()


if __name__ == "__main__":
    raise SystemExit(main())
