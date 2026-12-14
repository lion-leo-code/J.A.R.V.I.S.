"""runs one skill in its own python process. this file stands alone on purpose: it is started with
`python -I`, so it can import nothing from jarvis (in the packaged app, jarvis.exe --skill-runner calls main()). usage: sandbox_runner.py <mode> <skill.py> <in.json> <out.json>
where mode is "run" or "check". the result is written to the out file, never to stdout, so a skill
that prints cannot confuse jarvis."""

import importlib.util
import json
import sys
import traceback


def finish(path, **result):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(result, handle)


def main(argv=None):
    mode, skill_path, in_path, out_path = (sys.argv[1:] if argv is None else argv)[:4]
    try:
        spec = importlib.util.spec_from_file_location("jarvis_skill", skill_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except ModuleNotFoundError as exc:
        finish(out_path, ok=False, missing=exc.name or "", error=f"missing package: {exc.name}")
        return
    except BaseException:  # noqa: BLE001
        finish(out_path, ok=False, error="could not load the skill: " + traceback.format_exc(limit=3)[-700:])
        return
    run = getattr(module, "run", None)
    if not callable(run):
        finish(out_path, ok=False, error="the skill has no run function")
        return
    with open(in_path, encoding="utf-8") as handle:
        payload = json.load(handle)
    try:
        if mode == "check":
            selftest = getattr(module, "selftest", None)
            note = ""
            if callable(selftest):
                note = str(selftest(payload.get("ctx", {})) or "")
            finish(out_path, ok=True, output=note[:2000])
            return
        output = run(payload.get("args", {}), payload.get("ctx", {}))
        finish(out_path, ok=True, output=str(output if output is not None else "done")[:20000])
    except ModuleNotFoundError as exc:
        finish(out_path, ok=False, missing=exc.name or "", error=f"missing package: {exc.name}")
    except BaseException:  # noqa: BLE001
        finish(out_path, ok=False, error=traceback.format_exc(limit=4)[-900:])


if __name__ == "__main__":
    main()
