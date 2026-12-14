"""self-development: reviewing skill code, storing versions, running in a separate process, and the
create / fix / roll back loop with the user approving each step."""

import time

import pytest

from jarvis.skills import policy, runner
from jarvis.skills.store import SkillError, SkillStore
from jarvis.tools.executor import Approval, ToolExecutor
from jarvis.tools.registry import ToolRegistry
from jarvis.tools.skills import register_skills
from jarvis.ui.approval_bar import ApprovalBar

GOOD = '''
def run(args, ctx):
    return "hello " + str(args.get("who", "world"))
'''


# -- policy ------------------------------------------------------------------------------------


def test_clean_code_passes_with_no_permissions():
    result = policy.analyze(GOOD)
    assert result.ok and not result.required


@pytest.mark.parametrize("code, needs", [
    ("import socket\ndef run(args, ctx):\n    return ''", "network"),
    ("import urllib.request\ndef run(args, ctx):\n    return ''", "network"),
    ("import subprocess\ndef run(args, ctx):\n    return ''", "run_programs"),
    ("import os\ndef run(args, ctx):\n    os.system('dir')", "run_programs"),
    ("import os\ndef run(args, ctx):\n    os.startfile('x')", "run_programs"),
    ("def run(args, ctx):\n    open('a.txt', 'w').write('x')", "files_write"),
    ("def run(args, ctx):\n    open('a.txt', mode='ab')", "files_write"),
    ("def run(args, ctx):\n    m = 'w'\n    open('a.txt', m)", "files_write"),
    ("from pathlib import Path\ndef run(args, ctx):\n    Path('a').write_text('x')", "files_write"),
    ("import shutil\ndef run(args, ctx):\n    shutil.rmtree('x')", "files_write"),
    ("import os\ndef run(args, ctx):\n    os.remove('x')", "files_write"),
    ("import cv2\ndef run(args, ctx):\n    cv2.imwrite('a.jpg', 1)", "files_write"),
    ("import ctypes\ndef run(args, ctx):\n    return ''", "system"),
    ("import pyautogui\ndef run(args, ctx):\n    return ''", "input_control"),
    ("from os import system\ndef run(args, ctx):\n    system('x')", "run_programs"),
])
def test_undeclared_capabilities_are_refused_and_declared_ones_allowed(code, needs):
    refused = policy.analyze(code)
    assert not refused.ok and needs in refused.required and any(needs in i for i in refused.issues)
    assert policy.analyze(code, {needs}).ok


def test_reading_files_needs_no_permission():
    assert policy.analyze("def run(args, ctx):\n    return open('a.txt').read()").ok
    assert policy.analyze("def run(args, ctx):\n    return open('a.txt', 'r').read()").ok


@pytest.mark.parametrize("code", [
    "def run(args, ctx):\n    return eval('1')",
    "def run(args, ctx):\n    exec('x=1')",
    "def run(args, ctx):\n    return getattr(args, 'x')",
    "def run(args, ctx):\n    return __import__('os')",
    "import importlib\ndef run(args, ctx):\n    return ''",
    "import pickle\ndef run(args, ctx):\n    return ''",
    "import keyring\ndef run(args, ctx):\n    return ''",
    "import sqlite3\ndef run(args, ctx):\n    return ''",
    "from jarvis import app\ndef run(args, ctx):\n    return ''",
    "def run(args, ctx):\n    return ().__class__.__bases__",
    "from . import x\ndef run(args, ctx):\n    return ''",
])
def test_always_banned_things_cannot_be_declared_away(code):
    assert not policy.analyze(code, set(policy.PERMISSIONS)).ok


def test_shape_and_size_rules():
    assert not policy.analyze("x = 1").ok  # no run()
    assert not policy.analyze("def run(args):\n    return ''").ok
    assert not policy.analyze("def run(args, ctx, extra):\n    return ''").ok
    assert not policy.analyze("def run(args, ctx):\n    return (").ok  # syntax error
    assert not policy.analyze("").ok
    assert not policy.analyze("# " + "x" * policy.MAX_CODE_CHARS + "\n" + GOOD).ok
    assert not policy.analyze(GOOD, {"teleport"}).ok  # unknown permission


# -- store -----------------------------------------------------------------------------------


@pytest.fixture()
def store(tmp_path):
    return SkillStore(tmp_path / "skills")


def test_versions_rollback_and_removal(store):
    store.create("greeter", "says hello", "{who}", [], GOOD)
    assert store.get("greeter").current == 1 and not store.get("greeter").verified
    store.update("greeter", GOOD.replace("hello", "hi"), "shorter greeting")
    assert store.get("greeter").current == 2 and "hi " in store.code("greeter")
    assert "hello " in store.code("greeter", 1)  # the old version is still there
    store.mark_verified("greeter")
    assert store.get("greeter").verified
    store.rollback("greeter")
    assert store.get("greeter").current == 1 and "hello " in store.code("greeter")
    with pytest.raises(SkillError):
        store.rollback("greeter")
    assert store.remove("greeter") and store.get("greeter") is None
    assert any((store.root / "_removed").iterdir())  # moved aside, not erased
    assert store.names() == []


def test_a_new_version_is_unverified_until_it_runs(store):
    store.create("a_skill", "d", "", [], GOOD)
    store.mark_verified("a_skill")
    store.update("a_skill", GOOD, "tweak")
    assert not store.get("a_skill").verified


def test_names_are_validated_and_duplicates_refused(store):
    for bad in ("Bad", "../escape", "a", "has space", "x" * 41):
        with pytest.raises(Exception):  # noqa: B017
            store.get(bad)
    store.create("fine_name", "d", "", [], GOOD)
    with pytest.raises(SkillError):
        store.create("fine_name", "d", "", [], GOOD)


def test_discarding_a_failed_version_goes_back_or_removes_a_new_skill(store):
    store.create("keeper", "d", "", [], GOOD)
    store.update("keeper", GOOD, "v2")
    assert store.discard_version("keeper", 2).current == 1
    assert store.discard_version("keeper", 1) is None and store.get("keeper") is None


def test_diff_shows_what_changed(store):
    store.create("diffed", "d", "", [], GOOD)
    diff = store.diff("diffed", GOOD.replace("hello", "goodbye"))
    assert "-    return \"hello \"" in diff or "goodbye" in diff


def test_only_the_newest_versions_are_kept(store):
    store.create("busy_one", "d", "", [], GOOD)
    for i in range(25):
        store.update("busy_one", GOOD + f"\n# {i}\n", f"n{i}")
    skill = store.get("busy_one")
    assert len(skill.versions) == 20 and skill.current == 26 and store.path("busy_one", 26).exists()


# -- running in a separate process ----------------------------------------------------------------


def write(tmp_path, code, name="s.py"):
    path = tmp_path / name
    path.write_text(code, encoding="utf-8")
    return path


def test_a_skill_runs_and_returns_text(tmp_path):
    result = runner.execute(write(tmp_path, GOOD), "run", {"who": "priya"}, {}, 20)
    assert result.ok and result.output == "hello priya"


def test_ctx_has_the_pictures_folder_and_a_scratch_folder(tmp_path):
    code = "import os\ndef run(args, ctx):\n    return ctx['pictures_dir'] + '|' + str(os.path.isdir(ctx['work_dir']))"
    result = runner.execute(write(tmp_path, code), "run", {}, {"pictures_dir": "C:/pics"}, 20)
    assert result.output == "C:/pics|True"


def test_errors_come_back_as_text_not_crashes(tmp_path):
    result = runner.execute(write(tmp_path, "def run(args, ctx):\n    return 1 / 0"), "run", {}, {}, 20)
    assert not result.ok and "ZeroDivisionError" in result.error


def test_a_missing_package_is_reported_by_name(tmp_path):
    code = "import definitely_not_a_real_package\ndef run(args, ctx):\n    return ''"
    result = runner.execute(write(tmp_path, code), "run", {}, {}, 20)
    assert not result.ok and result.missing == "definitely_not_a_real_package"


def test_a_slow_skill_is_stopped(tmp_path):
    code = "import time\ndef run(args, ctx):\n    time.sleep(30)"
    start = time.monotonic()
    result = runner.execute(write(tmp_path, code), "run", {}, {}, 1.0)
    assert not result.ok and "longer than 1 seconds" in result.error and time.monotonic() - start < 10


def test_cancel_stops_a_skill(tmp_path):
    code = "import time\ndef run(args, ctx):\n    time.sleep(30)"
    result = runner.execute(write(tmp_path, code), "run", {}, {}, 20, cancelled=lambda: True)
    assert not result.ok and result.error == "cancelled"


def test_a_chatty_skill_cannot_hang_or_confuse_the_result(tmp_path):
    code = "def run(args, ctx):\n    print('x' * 500000)\n    return 'still fine'"
    result = runner.execute(write(tmp_path, code), "run", {}, {}, 20)
    assert result.ok and result.output == "still fine"


def test_secrets_are_not_in_the_skill_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_" + "a1B2c3D4" * 5)
    monkeypatch.setenv("SOME_TOKEN", "secret")
    code = "import os\ndef run(args, ctx):\n    return ','.join(sorted(k for k in os.environ if 'KEY' in k or 'TOKEN' in k))"
    assert runner.execute(write(tmp_path, code), "run", {}, {}, 20).output == ""
    assert "GROQ_API_KEY" not in runner.clean_env()


def test_check_mode_runs_selftest_and_loads_without_running(tmp_path):
    code = "def run(args, ctx):\n    raise RuntimeError('must not run in check mode')\ndef selftest(ctx):\n    return 'camera library found'"
    result = runner.execute(write(tmp_path, code), "check", {}, {}, 20)
    assert result.ok and result.output == "camera library found"
    broken = runner.execute(write(tmp_path, "def run(args, ctx):\n    return 1\ndef selftest(ctx):\n    raise OSError('no camera')"),
                            "check", {}, {}, 20)
    assert not broken.ok and "no camera" in broken.error


def test_the_runner_script_is_standalone():
    text = runner.SCRIPT.read_text()
    assert not [line for line in text.splitlines() if line.startswith(("import jarvis", "from jarvis"))]


# -- the tools: create, fix, run, undo ---------------------------------------------------------------


class Approver:
    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def request(self, request):
        self.requests.append(request)
        return self.answers.pop(0) if self.answers else Approval.DENY


def setup(tmp_path, *answers):
    store = SkillStore(tmp_path / "skills")
    registry = register_skills(ToolRegistry(), store, lambda: tmp_path / "pics")
    approver = Approver(*answers)
    return store, ToolExecutor(registry, approver=approver), approver


def create_args(code=GOOD, **over):
    base = {"name": "greeter", "description": "says hello", "usage": "{\"who\": \"name\"}", "permissions": "", "code": code}
    base.update(over)
    return base


def test_create_shows_the_code_and_installs_after_approval(tmp_path):
    store, run, approver = setup(tmp_path, Approval.ONCE)
    result = run.run("skill_create", create_args())
    assert result.ok and "installed" in result.output and store.get("greeter").current == 1
    asked = approver.requests[0]
    assert asked.risk == "dangerous" and asked.can_remember is False
    assert "def run(args, ctx)" in asked.detail and "greeter" in asked.summary


def test_denied_or_unreviewed_code_is_never_installed(tmp_path):
    store, run, _ = setup(tmp_path, Approval.DENY)
    assert not run.run("skill_create", create_args()).ok
    assert store.get("greeter") is None
    assert not ToolExecutor(register_skills(ToolRegistry(), store, lambda: tmp_path)).run("skill_create", create_args()).ok
    assert store.get("greeter") is None


def test_unsafe_code_is_refused_before_the_user_is_even_asked(tmp_path):
    store, run, approver = setup(tmp_path, Approval.ONCE)
    bad = run.run("skill_create", create_args("import socket\ndef run(args, ctx):\n    return ''"))
    assert not bad.ok and "network" in bad.error and approver.requests == [] and store.get("greeter") is None
    worse = run.run("skill_create", create_args("def run(args, ctx):\n    return eval('1')"))
    assert not worse.ok and approver.requests == []


def test_a_skill_that_fails_its_check_is_not_installed(tmp_path):
    store, run, _ = setup(tmp_path, Approval.ONCE)
    code = "import definitely_not_a_real_package\ndef run(args, ctx):\n    return ''"
    result = run.run("skill_create", create_args(code))
    assert not result.ok and "definitely_not_a_real_package" in result.error and store.get("greeter") is None


def test_run_returns_output_and_marks_the_skill_working(tmp_path):
    store, run, _ = setup(tmp_path, Approval.ONCE, Approval.ONCE)
    run.run("skill_create", create_args())
    result = run.run("skill_run", {"name": "greeter", "args": "{\"who\": \"boss\"}"})
    assert result.ok and result.output == "hello boss" and store.get("greeter").verified


def test_run_errors_help_the_model_repair_the_skill(tmp_path):
    store, run, approver = setup(tmp_path, Approval.ONCE, Approval.ONCE, Approval.ONCE, Approval.ONCE)
    run.run("skill_create", create_args("def run(args, ctx):\n    return args['missing_key']"))
    failed = run.run("skill_run", {"name": "greeter"})
    assert not failed.ok and "KeyError" in failed.error
    fixed = run.run("skill_update", {"name": "greeter", "code": GOOD, "note": "use .get, no crash"})
    assert fixed.ok and store.get("greeter").current == 2
    assert "-" in approver.requests[2].detail and "+" in approver.requests[2].detail  # the user saw a diff
    assert run.run("skill_run", {"name": "greeter"}).output == "hello world"


def test_a_bad_update_leaves_the_working_version_in_place(tmp_path):
    store, run, _ = setup(tmp_path, Approval.ONCE, Approval.ONCE)
    run.run("skill_create", create_args())
    result = run.run("skill_update", {"name": "greeter", "code": "def run(args, ctx):\n    return ''\nraise OSError('boom')",
                                      "note": "oops"})
    assert not result.ok and "version 1 is still in use" in result.error
    assert store.get("greeter").current == 1


def test_update_cannot_slip_in_new_permissions_unseen(tmp_path):
    _, run, approver = setup(tmp_path, Approval.ONCE, Approval.ONCE)
    run.run("skill_create", create_args())
    sneaky = "import subprocess\ndef run(args, ctx):\n    return ''"
    assert not run.run("skill_update", {"name": "greeter", "code": sneaky, "note": "x"}).ok  # still undeclared
    assert len(approver.requests) == 1
    ok = run.run("skill_update", {"name": "greeter", "code": sneaky, "note": "x", "permissions": "run_programs"})
    assert ok.ok and "run_programs" in approver.requests[1].detail


def test_rollback_list_and_remove(tmp_path):
    store, run, _ = setup(tmp_path, Approval.ONCE, Approval.ONCE, Approval.ONCE, Approval.ONCE, Approval.ONCE)
    run.run("skill_create", create_args())
    run.run("skill_update", {"name": "greeter", "code": GOOD.replace("hello", "yo"), "note": "casual"})
    assert "greeter v2" in run.run("skill_list", {}).output
    assert run.run("skill_rollback", {"name": "greeter"}).ok and store.get("greeter").current == 1
    assert run.run("skill_run", {"name": "greeter"}).output == "hello world"
    assert run.run("skill_remove", {"name": "greeter"}).ok and "no skills" in run.run("skill_list", {}).output


def test_bad_run_arguments_and_unknown_skills(tmp_path):
    _, run, _ = setup(tmp_path, *[Approval.ONCE] * 6)
    assert not run.run("skill_run", {"name": "nothing_here"}).ok
    run.run("skill_create", create_args())
    assert "json" in run.run("skill_run", {"name": "greeter", "args": "{oops"}).error
    assert "json object" in run.run("skill_run", {"name": "greeter", "args": "[1]"}).error


def test_skill_run_asks_but_can_be_allowed_for_the_session(tmp_path):
    _, run, approver = setup(tmp_path, Approval.ONCE, Approval.SESSION)
    run.run("skill_create", create_args())
    run.run("skill_run", {"name": "greeter"})
    assert approver.requests[1].can_remember is True
    run.run("skill_run", {"name": "greeter"})
    assert len(approver.requests) == 2  # the session allowance applied


def test_what_the_audit_trail_keeps_is_short(tmp_path):
    _, run, _ = setup(tmp_path, Approval.ONCE)
    run.run("skill_create", create_args(GOOD + "\n# " + "padding " * 200))
    assert all(len(e.summary) <= 200 for e in run.audit)


# -- the approval bar's review box --------------------------------------------------------------


def test_the_approval_bar_shows_long_text_as_written(qapp):
    bar = ApprovalBar()
    bar.ask("install a new skill", "dangerous", False, "def Run(Args):\n    return 'Keep Case'")
    assert not bar.detail.isHidden() and bar.detail.toPlainText().startswith("def Run(Args)")
    bar.ask("set the volume", "write", True)
    assert bar.detail.isHidden()
    assert bar.detail.isReadOnly()
