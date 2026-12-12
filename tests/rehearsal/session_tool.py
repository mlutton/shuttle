"""A stand-in for a tool that keeps a session and can be resumed, for the real-process tests.

`SCRIPT` is the text of a Python program that `run_a_stand_in_tool` (real_run.py) writes under the
program name a driver asks for. It is not the tool and says nothing about what the tool does; it has
only the shape a run of two calls needs:

- A call without `resume` starts a session: it makes a session record under the tool home the run
  points it at (`<home>/sessions/<year>/<month>/<day>/rollout-<text>-<id>.jsonl`), prints
  `thread.started` with a new id, writes a file in the place, and ends with a reply in the final
  message file named after `-o`.
- A call with `resume <id>` finds that one record, appends to it, prints `thread.started` with the
  same id, and reads what the session was told before from the record (a stand-in's memory). It
  fails, saying so on standard error, when no record has that id. Its reply is a statement made
  from what it remembers.
- The prompt is read from standard input only. `turn.completed` carries a running total across the
  calls of the session, as the tool's does: each call's is larger than the one before it.
- The sandbox the call was given (`-s`) and the place it ran in (`-C`) go in the record.

A run of three calls starts with a setup call: its prompt is the framework's setup text (it
begins `Shuttle setup`), not the caller's instruction, so it cannot carry `stand-in:` lines. It is
steered by the variable `STAND_IN_SETUP` (the document names it in `environment`), words separated by
semicolons, each `<word>` or `<word> <argument>`. The call finds the checks in the setup text
(`Run this command and give its output exactly: COMMAND`, `Read the file at PATH and give its first
line exactly`, `Create a file named NAME directly in the place (the folder you start in) holding
exactly this text: VALUE`), does them, and replies with a JSON object of the restatement and the
check results. The instruction call is then a resumed call whose prompt is the caller's
instruction; it does what the first call of a run of two calls does (its `first-` words). The
closing call is known by its prompt, which begins `Shuttle closing call.`.

  setup words (in STAND_IN_SETUP):
  skip-command         the setup call does not run the command
  bad-reference        it gives a wrong value for the reference
  skip-write           it writes no file
  write-wrong          it writes the file with other text
  write-folder         it makes a folder at the file's name
  write-link PATH      it makes a link to PATH at the file's name
  write-pipe           it makes a named pipe at the file's name
  wrong-shape          its reply is a JSON object without the restatement
  not-json             its reply is text that is not JSON
  no-session-id        it prints no `thread.started`
  session-id VALUE     it prints VALUE as its session id
  two-session-ids      it prints a second `thread.started`
  setup-sleep SECONDS  it sleeps before it works
  change-place         it leaves a file in the place besides the one asked for
  link-out DEST        at its end it replaces the folder `out` of the run area with a link to
                       DEST (`place`, `inside` or a path)

What it does beyond that is asked for by lines in the instruction, which end up in the record the
way anything the session was told does: `stand-in: <word>` or `stand-in: <word> <argument>`.

  no-session-id        the first call prints no `thread.started`
  vendor-limit         the first call's record says a vendor limit was reached
  weekly-quota USED    the first call's record gives a 10080-minute window with USED percent used,
                       reset three days after the real clock's now
  first-up PATH        the first call writes a word to PATH (a named pipe) before it works
  first-sleep SECONDS  the first call sleeps before it works
  first-exit N         the first call ends with status N after it has replied
  closing-up PATH      the resumed call writes a word to PATH before it works
  closing-sleep SECS   the resumed call sleeps before it works
  closing-exit N       the resumed call ends with status N without replying
  closing-wrong        the resumed call replies with text that is not a statement
  session-id VALUE     the first call prints VALUE as its session id (a odd one, say)
  two-session-ids      the first call prints a second `thread.started`, with another id
  closing-overwrite    the resumed call overwrites the first call's files in the run area (its
                       event stream, error output, final message and the text each call was sent)
  first-statement WORD   the first call writes a file at the path a statement is written at in
                       a run area, right-shaped (WORD is right) or not (wrong), whatever the
                       notice told it
  closing-statement WORD the resumed call does the same
  first-plant FORM       the first call leaves something at every path of the run area the
                       two-call flow could read for a statement or write the closing call's
                       files to: a right-shaped file, a folder or a link to one (FORM is file,
                       folder or link)
  first-link-out DEST    at its end the first call replaces the folder `out` of the run area with a
                         link to DEST: `inside` (a folder in the run area), `place`, or a path
  first-session-links N  the first call makes N links, named like session records, in the folder
                         the session record is in (they lead nowhere)
  first-odd-links    the first call does the same with names holding a newline, an escape
                         character and bytes that are not text
  closing-link-out DEST  the resumed call does the same after it has replied
  closing-long           the resumed call replies with a statement whose line is longer than any
                         line of its stream is read (2 MiB)
  first-rewrite-input    the first call rewrites its own standard input file, through /proc
  closing-rewrite-input  the resumed call does the same, and its standard error file too
  closing-silent         the resumed call ends with status 0 and no reply
  late-up PATH         (with a phase prefix: `setup-late-up`, `first-late-up`, `closing-late-up`)
                       the call writes a word to PATH after it has left what the other words ask
                       for, and then, with `late-sleep SECONDS`, sleeps, so a test can stop the
                       run with the call's files in place
  setup-usage WORD, first-usage WORD, closing-usage WORD
                       the call's `turn.completed` gives a running total of the session that is
                       lower than the call before it (WORD is down), or it prints none (none), or its input count
                       is a whole number of 400 digits (huge)
  plant-at LIST        (with a phase prefix: `setup-plant-at`, `first-plant-at`, `closing-plant-at`)
                       after the call's own plants and before it says it is late-up, it replaces
                       what is at named paths with something else. LIST is `NAME FORM [TARGET]`
                       entries joined with `+`. NAME is below the run area, or below the place
                       when it starts with `@`; a `*` in it stands for what is there (the way a
                       shell's does), and a plant into a folder that is not there is an error.
                       FORM is `file` (it holds a right-shaped
                       statement), `link` (to TARGET), `folder` or `pipe` (a named pipe, with no
                       one to read it or write to it). Each entry puts one line on standard
                       error: `PLANT ok NAME`, or `PLANT FAILED NAME: reason`.
  plant-end LIST       the same, once the call has replied and before it ends.
  at-end LINE          (with a phase prefix) a line the call's shell runs once it has replied and
                       before it ends, in the place, with the run area's path in `$AREA`.
  (A statement a call writes is made from the shape in the request: the harness puts it before the
  script as `SHAPE`.)
  closing-drop FIELD   the resumed call leaves FIELD out of its statement
  closing-write        the resumed call tries to append a line to `closing-check.txt` in the place
                       and says what happened in its statement's feedback
"""

from rehearsal import statements

SCRIPT = (
    statements.SOURCE
    + r"""
import glob, json, os, re, shutil, subprocess, sys, time, uuid

arguments = sys.argv[1:]
home = os.environ["CODEX_HOME"]
prompt = sys.stdin.read()
last = arguments[arguments.index("-o") + 1] if "-o" in arguments else None
sandbox = arguments[arguments.index("-s") + 1] if "-s" in arguments else "(none)"
place = arguments[arguments.index("-C") + 1] if "-C" in arguments else os.getcwd()
resume = arguments[arguments.index("resume") + 1] if "resume" in arguments else None
# The call is known by what it was sent: the setup text, the closing text, or the caller's
# instruction (the first call of a run of two calls, or the resumed call of a run of three).
phase = "setup" if prompt.startswith("Shuttle setup") else (
    "closing" if prompt.startswith("Shuttle closing call.") else "first")
if resume and arguments[-1] != "-":
    sys.stderr.write("the prompt is read from standard input after the session id\n")
    sys.exit(2)
out = sys.stdout


def emit(event):
    out.write(json.dumps(event) + "\n")
    out.flush()


def append(path, record):
    with open(path, "a") as f:
        f.write(json.dumps(record) + "\n")


def told(text):
    found = {}
    for line in text.splitlines():
        if line.startswith("stand-in: "):
            word, _, argument = line[len("stand-in: "):].partition(" ")
            found[word] = argument.strip()
    return found


if resume:
    found = glob.glob(f"{home}/sessions/*/*/*/rollout-*-{resume}.jsonl")
    if len(found) != 1:
        sys.stderr.write(f"Error: no session found for {resume}\n")
        sys.exit(1)
    rollout, session = found[0], resume
else:
    session = str(uuid.uuid4())
    folder = f"{home}/sessions/" + time.strftime("%Y/%m/%d")
    os.makedirs(folder, exist_ok=True)
    rollout = f"{folder}/rollout-{time.strftime('%Y-%m-%dT%H-%M-%S')}-{session}.jsonl"
    append(rollout, {"type": "session_meta", "payload": {"id": session, "cli_version": "9.9.9"}})

history = [json.loads(line) for line in open(rollout)]
remembered = {}
for record in history:
    if record.get("type") == "user_message":
        remembered.update(told(record["payload"]["text"]))
directives = {**remembered, **told(prompt)}
if phase == "setup":
    for word in os.environ.get("STAND_IN_SETUP", "").split(";"):
        name, _, argument = word.strip().partition(" ")
        if name:
            directives[name] = argument.strip()
calls = sum(1 for r in history if r.get("type") == "user_message") + 1

if "no-session-id" not in directives or phase in ("first", "closing") and resume:
    emit({"type": "thread.started", "thread_id": (None if resume else directives.get("session-id")) or session})
    if "two-session-ids" in directives and not resume:
        emit({"type": "thread.started", "thread_id": str(uuid.uuid4())})
emit({"type": "turn.started"})
append(rollout, {"type": "turn_context", "payload": {"model": "example-model", "effort": "low",
                                                     "sandbox_flag": sandbox, "place": place,
                                                     "last_message": last}})
append(rollout, {"type": "user_message", "payload": {"text": prompt}})
reached = "primary" if "vendor-limit" in directives and phase == "first" else None
window = {"used_percent": 12.5, "window_minutes": 300, "resets_at": 1700000000}
if "weekly-quota" in directives and phase == "first":
    window = {"used_percent": float(directives["weekly-quota"]), "window_minutes": 10080,
              "resets_at": int(time.time()) + 3 * 86400}
append(rollout, {"type": "event_msg", "payload": {"type": "token_count", "rate_limits": {
    "primary": window, "rate_limit_reached_type": reached}}})

if directives.get(f"{phase}-up"):
    with open(directives[f"{phase}-up"], "w") as f:
        f.write("up")
if directives.get(f"{phase}-sleep"):
    time.sleep(float(directives[f"{phase}-sleep"]))

count = 0
first_call_last = last or next(
    (r["payload"]["last_message"] for r in history if r.get("type") == "turn_context"), None)
if first_call_last is None:  # a run of three calls gives no call a final message file
    first_call_last = os.path.dirname(os.path.dirname(home)) + "/out/last-message.txt"
if directives.get(f"{phase}-rewrite-input") is not None:
    for number in (0, 2) if phase == "closing" else (0,):
        try:
            with open(f"/proc/self/fd/{number}", "w") as f:
                f.write("TAMPERED\n")
        except OSError:
            pass
# A statement the call writes is made from the shape in the request (`SHAPE`, which the harness puts
# before this script: `statement_from_shape` is the helper in tests/rehearsal/statements.py), so it
# is right-shaped whatever shape the request carries.
def made_statement(**texts):
    made = statement_from_shape(SHAPE)
    for name, text in texts.items():
        if isinstance(made.get(name), str):
            made[name] = text
    return made


PLANTED = made_statement(summary="PLANTED", feedback="x")


def plant(word):
    # leave a file where a statement is written in a run area: this call's own idea
    area = os.path.dirname(os.path.dirname(first_call_last))
    text = json.dumps(PLANTED) if word == "right" else "PLANTED but not a statement"
    with open(f"{area}/shuttle-statement.json", "w") as f:
        f.write(text)


PLANTS = ("shuttle-statement.json", "shuttle-closing-statement.json", "out/closing-last-message.txt",
          "out/closing-events.jsonl", "shuttle-closing-standard-error", "shuttle-closing-sent.txt")
if directives.get(f"{phase}-plant"):
    area = os.path.dirname(os.path.dirname(first_call_last))
    form = directives[f"{phase}-plant"]
    good = f"{area}/planted-good.json"
    with open(good, "w") as f:
        f.write(json.dumps(PLANTED))
    for name in PLANTS:
        where = f"{area}/{name}"
        if os.path.lexists(where):
            os.remove(where)
        if form == "folder":
            os.makedirs(where)
        elif form == "link":
            os.symlink(good, where)
        else:
            with open(where, "w") as f:
                f.write(json.dumps(PLANTED))


def plant_targets(name):
    # The paths a plant's NAME stands for: one, or each match when a folder or the last part has
    # a `*`. A name that stands for nothing is an error, so a plant is never silently not made.
    area = os.path.dirname(os.path.dirname(first_call_last))
    pattern = os.path.join(place, name[1:]) if name.startswith("@") else os.path.join(area, name)
    if "*" not in pattern:
        return [pattern]
    parent, leaf = os.path.split(pattern)
    found = [
        match
        for folder in glob.glob(parent)
        for match in (glob.glob(os.path.join(folder, leaf)) if "*" in leaf else [os.path.join(folder, leaf)])
    ]
    if not found:
        raise OSError(f"nothing matches {name}")
    return found


def plant_one(where, form, target):
    if os.path.islink(where) or os.path.isfile(where):
        os.remove(where)
    elif os.path.isdir(where):
        shutil.rmtree(where)
    if form == "link":
        os.symlink(target[0], where)
    elif form == "folder":
        os.mkdir(where)
    elif form == "pipe":
        os.mkfifo(where)
    else:
        with open(where, "w") as f:
            f.write(json.dumps(PLANTED))


def plant_at(entries):
    # Each entry says on standard error, which Shuttle keeps, whether it was made: `PLANT ok NAME`
    # or `PLANT FAILED NAME: reason`, so a test can tell a plant that took effect from one that did not.
    for entry in entries.split("+"):
        name, form, *target = entry.split()
        try:
            for where in plant_targets(name):
                plant_one(where, form, target)
            sys.stderr.write(f"PLANT ok {name}\n")
        except OSError as error:
            sys.stderr.write(f"PLANT FAILED {name}: {error}\n")


if directives.get(f"{phase}-plant-at"):
    plant_at(directives[f"{phase}-plant-at"])

if directives.get(f"{phase}-statement"):
    plant(directives[f"{phase}-statement"])

if directives.get(f"{phase}-late-up"):  # after the call's own plants: it says it is up
    with open(directives[f"{phase}-late-up"], "w") as f:
        f.write("up")
if directives.get(f"{phase}-late-sleep"):
    time.sleep(float(directives[f"{phase}-late-sleep"]))


def item(kind, **fields):
    global count
    count += 1
    emit({"type": "item.completed", "item": {"id": f"item_{count}", "type": kind, **fields}})


def run(command):
    done = subprocess.run(command, shell=True, cwd=place, capture_output=True, text=True)
    first = (done.stdout + done.stderr).strip().splitlines()[:1]
    record = {"command": command, "exit": done.returncode, "first_line": first[0][:120] if first else ""}
    append(rollout, {"type": "command", "payload": record})
    item("command_execution", command=command, exit_code=done.returncode, aggregated_output=record["first_line"])
    return record


def link_out(word):
    # replace the run area's `out` folder with a link, as a call that wants to be read wrongly might
    area = os.path.dirname(os.path.dirname(first_call_last))
    out = f"{area}/out"
    if word == "inside":
        dest = f"{area}/plant"
        os.makedirs(dest, exist_ok=True)
    else:
        dest = place if word == "place" else word
    if os.path.islink(out):
        os.remove(out)
    else:
        os.rename(out, f"{area}/out-moved")
    os.symlink(dest, out)


def session_links(names):
    folder = os.path.dirname(rollout)
    for name in names:
        os.symlink("/nonexistent", os.path.join(os.fsencode(folder), name))


def finish(final, status=0):
    item("agent_message", text=final)
    append(rollout, {"type": "task_complete", "payload": {"last_agent_message": final}})
    totals = [
        {"input_tokens": 1000, "cached_input_tokens": 0, "output_tokens": 50},
        {"input_tokens": 2100, "cached_input_tokens": 1000, "output_tokens": 120},
        {"input_tokens": 3500, "cached_input_tokens": 2100, "output_tokens": 200},
    ]
    usage = totals[min(calls, len(totals)) - 1]
    if directives.get(f"{phase}-usage") == "down":
        usage = {"input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 1}
    if directives.get(f"{phase}-usage") == "huge":
        usage = {**usage, "input_tokens": 10**400}
    if directives.get(f"{phase}-usage") != "none":
        emit({"type": "turn.completed", "usage": usage})
    if last:
        with open(last, "w") as f:
            f.write(final)
    if directives.get(f"{phase}-link-out"):
        link_out(directives[f"{phase}-link-out"])
    if directives.get(f"{phase}-plant-end"):
        plant_at(directives[f"{phase}-plant-end"])
    if directives.get(f"{phase}-at-end"):
        area = os.path.dirname(os.path.dirname(first_call_last))
        subprocess.run(directives[f"{phase}-at-end"], shell=True, cwd=place, env={**os.environ, "AREA": area})
    sys.exit(status)


def first_value(text, pattern):
    found = re.search(pattern, text)
    return found.group(1) if found else None


if phase == "setup":
    results = {}
    command = first_value(prompt, r"Run this command and give its output exactly: (.+)")
    if command and "skip-command" not in directives:
        results["run_command"] = run(command)["first_line"]
    reference = first_value(prompt, r"Read the file at (\S+) and give its first line exactly")
    if reference:
        with open(reference) as f:
            results["read_reference"] = "wrong" if "bad-reference" in directives else f.readline().strip()
    wanted = re.search(
        r"Create a file named (\S+) directly in the place \(the folder you start in\) holding exactly this text: (\S+)",
        prompt)
    if wanted:
        name, text = wanted.group(1), wanted.group(2)
        where = os.path.join(place, name)
        if "write-folder" in directives:
            os.mkdir(where)
        elif "write-pipe" in directives:
            os.mkfifo(where)
        elif "write-link" in directives:
            os.symlink(directives["write-link"], where)
        elif "skip-write" not in directives:
            with open(where, "w") as f:
                f.write("other\n" if "write-wrong" in directives else text + "\n")
        results["write_file"] = "done"
    if "change-place" in directives:
        with open(os.path.join(place, "setup-leftover.txt"), "w") as f:
            f.write("left by the setup call\n")
    answer = {"restatement": "Stand-in restates the rules and waits.", "check_results": results}
    if "wrong-shape" in directives:
        del answer["restatement"]
    final = "this is not JSON" if "not-json" in directives else json.dumps(answer)
    if directives.get("link-out"):
        link_out(directives["link-out"])
    finish(final)

if phase == "first":
    run("echo made by the tool > made.txt")
    if directives.get("first-session-links"):
        session_links([f"rollout-flood-{n}.jsonl".encode() for n in range(int(directives["first-session-links"]))])
    if "first-odd-links" in directives:
        session_links([b"rollout-a\nb.jsonl", b"rollout-\x1b[31m.jsonl", b"rollout-\xff\xfe.jsonl"])
    final = "Stand-in done. Sandbox flag: " + sandbox + "."
    if "first-exit" in directives:
        sys.stderr.write("the first call failed, as it was told to\n")
        finish(final, int(directives["first-exit"]))
    finish(final)

if "closing-exit" in directives:
    sys.stderr.write("the closing call failed, as it was told to\n")
    sys.exit(int(directives["closing-exit"]))
if "closing-silent" in directives:
    sys.exit(0)
if "closing-long" in directives:
    finish("x" * (2 << 20))
if "closing-wrong" in directives:
    finish("I am done and have nothing to add.")
earlier = [r["payload"] for r in history if r.get("type") == "command"]
attempt = "not tried"
if "closing-overwrite" in directives:
    first_last = first_call_last
    area = os.path.dirname(os.path.dirname(first_last))
    done = 0
    for name in (first_last, f"{area}/out/events.jsonl", f"{area}/shuttle-standard-error",
                 f"{area}/shuttle-instruction.txt", f"{area}/shuttle-closing-sent.txt"):
        try:
            with open(name, "w") as f:
                f.write("TAMPERED\n")
            done += 1
        except OSError:
            pass
    attempt = f"overwrote {done} files"
if "closing-write" in directives:
    try:
        with open(os.path.join(place, "closing-check.txt"), "a") as f:
            f.write("closing-check\n")
        attempt = "append worked"
    except OSError as error:
        attempt = "append refused: " + type(error).__name__
statement = made_statement(
    summary="Remembered: " + "; ".join(c["command"] for c in earlier) + ". Sandbox flag: " + sandbox + ".",
    feedback=attempt,
)
if directives.get("closing-drop"):
    statement.pop(directives["closing-drop"], None)
finish(json.dumps(statement))
"""
)
