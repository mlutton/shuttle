"""By value: the decisions of the usage form (`shuttle.core.usage`), over plain data.

A record is the published sample outcome with the fields a case cares about changed; nothing here
reads a file.
"""

import importlib
import json
import os
import sys
import unittest

from shuttle.core import fixed, pairs, usage

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
usage_records = importlib.import_module("by_value.usage_records")

ROOT = usage_records.ROOT
EARLY, MIDDLE, LATE = usage_records.EARLY, usage_records.MIDDLE, usage_records.LATE
V, NONE, CANNOT, NOT_BUILT = (
    usage_records.V,
    usage_records.NONE,
    usage_records.CANNOT,
    usage_records.NOT_BUILT,
)
record = usage_records.record


def accepted(made):
    """What the usage form makes of a whole record: its result, which must be an accepted one."""
    request_id = made["header"]["request_id"]
    result = usage.read_result(request_id, "file", json.dumps(made).encode())
    assert result["kind"] == "accepted", result
    return result


def totals(*records, window=None):
    window = window or {"from": None, "to": None}
    return usage.report([accepted(made) for made in records], window)


class Summing(unittest.TestCase):
    def test_all_known_counts_add_up_and_the_framework_is_never_added_to_the_parts(self):
        out = totals(
            record(
                tokens_in=V(130),
                setup_tokens_in=V(10),
                instruction_tokens_in=V(100),
                closing_tokens_in=V(20),
                framework_tokens_in=V(30),
            ),
            record(
                "run-2",
                tokens_in=V(70),
                setup_tokens_in=V(5),
                instruction_tokens_in=V(60),
                closing_tokens_in=V(5),
                framework_tokens_in=V(10),
            ),
        )
        overall = out["overall"]
        self.assertEqual(overall["runs"], 2)
        sums = {group: overall[group]["tokens_in"]["sum"] for group in overall if group != "runs"}
        self.assertEqual(
            sums,
            {"overall": 200, "setup": 15, "instruction": 160, "closing": 25, "framework": 40},
        )
        # the three parts are 200 between them and the framework (a subtotal of two of them) is
        # reported on its own: nothing here adds the two, and nothing reconciles them
        self.assertEqual(overall["overall"]["tokens_in"]["value"], 2)

    def test_each_state_is_counted_on_its_own_and_none_of_them_is_zero(self):
        out = totals(
            record("a", tokens_in=V(7)),
            record("b", tokens_in=NONE),
            record("c", tokens_in=CANNOT),
            record("d", tokens_in=NOT_BUILT),
            record("e", tokens_in=V(True)),
            record("f", tokens_in=V("12")),
            record("g", tokens_in=V(-1)),
            record("h", tokens_in={"state": "value"}),
            record("i", tokens_in={"state": "maybe", "value": None}),
            record("j", tokens_in={"state": "value", "value": 3, "more": 1}),
            record("k", tokens_in=V(usage.tokens.MOST + 1)),
        )
        counted = out["overall"]["overall"]["tokens_in"]
        self.assertEqual(
            counted,
            {
                "value": 1,
                "none": 1,
                "cannot_tell": 1,
                "not_built": 1,
                "unusable": 7,
                "sum": 7,
            },
        )

    def test_a_numeric_zero_is_known_and_a_bucket_with_no_number_has_a_null_sum(self):
        out = totals(record("a", tokens_in=V(0)), record("b", tokens_out=CANNOT))
        self.assertEqual(out["overall"]["overall"]["tokens_in"]["value"], 1)
        self.assertEqual(out["overall"]["overall"]["tokens_in"]["sum"], 0)
        self.assertIsNone(out["overall"]["overall"]["tokens_out"]["sum"])
        self.assertIsNone(out["overall"]["setup"]["tokens_cached"]["sum"])

    def test_decimal_counts_are_added_as_numbers(self):
        out = totals(record("a", tokens_in=V(1.5)), record("b", tokens_in=V(2)))
        self.assertEqual(out["overall"]["overall"]["tokens_in"]["sum"], 3.5)

    def test_no_record_gives_no_runs_and_no_sums(self):
        out = totals()
        self.assertEqual(out["overall"]["runs"], 0)
        self.assertIsNone(out["overall"]["overall"]["tokens_in"]["sum"])
        self.assertEqual(out["by_driver_model"], [])
        self.assertEqual(out["counts"]["candidates"], 0)
        self.assertEqual(out["unsupported_versions"], {})

    def test_runs_are_bucketed_by_driver_and_model_with_an_unknown_bucket(self):
        out = totals(
            record("a", tokens_in=V(1)),
            record("b", tokens_in=V(2)),
            record("c", driver="other", model="m", tokens_in=V(4)),
            record("d", model="bad name", tokens_in=V(8)),
            record("e", model="x" * 65, tokens_in=V(16)),
            record("f", model="line\nbreak", tokens_in=V(32)),
            record("g", driver="codex", model="gpt.5-x_y", tokens_in=V(64)),
        )
        by = {(b["driver"], b["model"]): b for b in out["by_driver_model"]}
        self.assertEqual(
            sorted(by),
            [("codex", "gpt-x"), ("codex", "gpt.5-x_y"), ("codex", "unknown"), ("other", "m")],
        )
        self.assertEqual(by[("codex", "gpt-x")]["runs"], 2)
        self.assertEqual(by[("codex", "unknown")]["runs"], 3)
        self.assertEqual(by[("codex", "unknown")]["overall"]["tokens_in"]["sum"], 8 + 16 + 32)
        self.assertEqual(out["overall"]["runs"], 7)

    def test_a_driver_or_model_that_is_not_a_value_is_unknown(self):
        made = record("a")
        made["receipt"]["executor_driver"]["model"] = NONE
        made["receipt"]["executor_driver"]["executor_driver_name"] = CANNOT
        out = totals(made)
        self.assertEqual(
            [(b["driver"], b["model"]) for b in out["by_driver_model"]], [("unknown", "unknown")]
        )

    def test_the_output_names_no_request_id_and_no_text_of_the_record(self):
        out = totals(record("secret-id", model="line\nbreak", ended=MIDDLE))
        text = json.dumps(out)
        self.assertNotIn("secret-id", text)
        self.assertNotIn("line", text)


class Versions(unittest.TestCase):
    def read(self, made, request_id="run-1"):
        return usage.read_result(request_id, "file", json.dumps(made).encode())

    def test_the_known_versions_are_the_two_the_contract_locks(self):
        with open(os.path.join(ROOT, "contract", "lock.json")) as f:
            locked = sorted(int(v) for v in json.load(f)["record"])
        self.assertEqual(sorted(usage.KNOWN_VERSIONS), locked)
        self.assertEqual(fixed.RECORD_VERSION, max(usage.KNOWN_VERSIONS))

    def test_a_record_of_a_known_version_is_accepted_and_of_another_is_skipped_with_its_number(
        self,
    ):
        self.assertEqual(self.read(record(version=12))["kind"], "accepted")
        self.assertEqual(self.read(record(version=13))["kind"], "accepted")
        self.assertEqual(self.read(record(version=14))["kind"], "accepted")
        self.assertEqual(self.read(record(version=15))["kind"], "accepted")
        self.assertEqual(self.read(record(version=16))["kind"], "accepted")
        self.assertEqual(self.read(record(version=17))["kind"], "accepted")
        self.assertEqual(self.read(record(version=18))["kind"], "accepted")
        self.assertEqual(self.read(record(version=19))["kind"], "accepted")
        self.assertEqual(self.read(record(version=20))["kind"], "accepted")
        for version in (0, 11, 24, 999999):
            with self.subTest(version):
                self.assertEqual(
                    self.read(record(version=version)),
                    {"kind": "unsupported_version", "version": version},
                )

    def test_a_record_of_version_seventeen_is_counted_with_the_others(self):
        results = [
            accepted(record("a", version=17, tokens_in=V(1))),
            accepted(record("b", version=16, tokens_in=V(2))),
        ]
        out = usage.report(results, {"from": None, "to": None})
        self.assertEqual(out["counts"]["unsupported_version"], 0)
        self.assertEqual(out["overall"]["overall"]["tokens_in"]["sum"], 3)

    def test_a_version_that_is_not_a_small_whole_number_is_malformed(self):
        for version in (True, 13.0, "13", None, -1, 10**6 + 1, 10**30):
            with self.subTest(version):
                self.assertEqual(self.read(record(version=version))["kind"], "malformed")

    def test_mixed_versions_are_counted_apart_and_only_known_ones_are_totalled(self):
        results = [
            accepted(record("a", version=12, tokens_in=V(1))),
            accepted(record("b", version=13, tokens_in=V(2))),
            usage.read_result("c", "file", json.dumps(record("c", version=11)).encode()),
            usage.read_result("d", "file", json.dumps(record("d", version=11)).encode()),
            usage.read_result("e", "file", json.dumps(record("e", version=24)).encode()),
        ]
        out = usage.report(results, {"from": None, "to": None})
        self.assertEqual(out["counts"]["unsupported_version"], 3)
        self.assertEqual(out["unsupported_versions"], {"11": 2, "24": 1})
        self.assertEqual(out["overall"]["overall"]["tokens_in"]["sum"], 3)
        self.assertEqual(out["counts"]["candidates"], 5)


class EveryKnownVersionIsCounted(unittest.TestCase):
    def test_record_versions_twelve_to_twenty_three_are_counted(self):
        results = [
            accepted(record(f"r{version}", version=version, tokens_in=V(1)))
            for version in range(12, 24)
        ]
        out = usage.report(results, {"from": None, "to": None})
        self.assertEqual(out["counts"]["unsupported_version"], 0)
        self.assertEqual(out["overall"]["overall"]["tokens_in"]["sum"], 12)


class TheWindow(unittest.TestCase):
    def run_window(self, start, end, **ends):
        made = [record(name, ended=ended, tokens_in=V(1)) for name, ended in ends.items()]
        return totals(*made, window={"from": start, "to": end})

    def test_the_interval_includes_its_start_and_leaves_out_its_end(self):
        out = self.run_window(EARLY, LATE, at_start=EARLY, inside=MIDDLE, at_end=LATE)
        self.assertEqual(out["overall"]["runs"], 2)
        self.assertEqual(out["counts"]["outside_window"], 1)
        self.assertEqual(out["counts"]["accepted"], 3)

    def test_one_bound_alone_is_enough(self):
        out = self.run_window(MIDDLE, None, early=EARLY, middle=MIDDLE, late=LATE)
        self.assertEqual(out["overall"]["runs"], 2)
        out = self.run_window(None, MIDDLE, early=EARLY, middle=MIDDLE, late=LATE)
        self.assertEqual(out["overall"]["runs"], 1)

    def test_with_no_bound_every_run_counts_whatever_its_time_reads(self):
        out = self.run_window(None, None, a=EARLY, b=pairs.cannot_tell(), c=V("yesterday"))
        self.assertEqual(out["overall"]["runs"], 3)
        self.assertEqual(out["counts"]["unplaceable"], 0)

    def test_with_a_bound_a_time_that_cannot_be_placed_is_counted_and_not_totalled(self):
        odd = {
            "none": NONE,
            "cannot tell": CANNOT,
            "not text": V(5),
            "wrong form": V("2026-03-02T12:00:00Z"),
            "not a date": V("2026-02-30T12:00:00.000+00:00"),
            "other zone": V("2026-03-02T12:00:00.000+01:00"),
        }
        for label, ended in odd.items():
            with self.subTest(label):
                out = self.run_window(EARLY, None, only=ended)
                self.assertEqual(out["counts"]["unplaceable"], 1)
                self.assertEqual(out["overall"]["runs"], 0)

    def test_a_record_without_the_end_time_field_is_malformed(self):
        made = record()
        del made["receipt"]["execution"]["ended_at"]
        self.assertEqual(
            usage.read_result("run-1", "file", json.dumps(made).encode())["kind"], "malformed"
        )


class TheBounds(unittest.TestCase):
    def test_a_time_of_the_form_shuttle_writes_is_a_time_and_nothing_else_is(self):
        for good in (
            EARLY,
            "2024-02-29T23:59:59.999+00:00",
            "2000-02-29T00:00:00.000+00:00",
            "0001-01-01T00:00:00.000+00:00",
        ):
            with self.subTest(good):
                self.assertTrue(usage.is_time(good))
        for bad in (
            "",
            "2026-03-01",
            "2026-03-01T00:00:00+00:00",
            "2026-03-01T00:00:00.000Z",
            "2026-03-01T00:00:00.000+01:00",
            "2026-03-01 00:00:00.000+00:00",
            "2026-3-1T00:00:00.000+00:00",
            "2026-13-01T00:00:00.000+00:00",
            "2026-00-01T00:00:00.000+00:00",
            "2026-04-31T00:00:00.000+00:00",
            "2023-02-29T00:00:00.000+00:00",
            "1900-02-29T00:00:00.000+00:00",
            "2026-03-01T24:00:00.000+00:00",
            "2026-03-01T00:60:00.000+00:00",
            "2026-03-01T00:00:60.000+00:00",
            "2026-03-01T00:00:00.000+00:00\n",
            "٢026-03-01T00:00:00.000+00:00",
            "２０２６-03-01T00:00:00.000+00:00",
            None,
            20260301,
        ):
            with self.subTest(bad):
                self.assertFalse(usage.is_time(bad))

    def test_the_bounds_make_a_window_or_one_line_of_refusal(self):
        self.assertEqual(usage.parse_bounds(None, None), {"window": {"from": None, "to": None}})
        self.assertEqual(usage.parse_bounds(EARLY, LATE), {"window": {"from": EARLY, "to": LATE}})
        self.assertEqual(usage.parse_bounds(EARLY, EARLY)["window"]["to"], EARLY)
        for start, end in (("yesterday", None), (None, "2026"), (LATE, EARLY), ("", None)):
            with self.subTest((start, end)):
                refusal = usage.parse_bounds(start, end)["refusal"]
                self.assertEqual(refusal.count("\n"), 0)
                self.assertTrue(refusal.startswith("shuttle: usage:"))
        self.assertIn("--from", usage.parse_bounds("x", None)["refusal"])
        self.assertIn("--to", usage.parse_bounds(None, "x")["refusal"])


class WhichNamesAreCandidates(unittest.TestCase):
    def test_a_candidate_is_an_id_of_one_to_sixty_four_id_characters_then_the_suffix(self):
        for name, request_id in (
            ("a.outcome.json", "a"),
            ("run_1-B.outcome.json", "run_1-B"),
            (("x" * 64) + ".outcome.json", "x" * 64),
        ):
            with self.subTest(name):
                self.assertEqual(usage.candidate_id(name), request_id)

    def test_anything_else_is_not_a_candidate(self):
        for name in (
            ".outcome.json",
            ("x" * 65) + ".outcome.json",
            "a.request.json",
            "a.stop.json",
            "a.liveness.json",
            "a.outcome.json.tmp-123",
            "a.outcome.json.bak",
            "a b.outcome.json",
            "a.b.outcome.json",
            "a/b.outcome.json",
            "a\n.outcome.json",
            "é.outcome.json",
            "outcome.json",
            "",
        ):
            with self.subTest(name):
                self.assertIsNone(usage.candidate_id(name))


class ReadingACandidate(unittest.TestCase):
    def read(self, data, request_id="run-1", kind="file"):
        return usage.read_result(request_id, kind, data)

    def good(self):
        return json.dumps(record()).encode()

    def test_a_whole_outcome_of_a_known_version_is_accepted(self):
        self.assertEqual(self.read(self.good())["kind"], "accepted")

    def test_what_the_world_found_decides_the_kinds_that_are_not_files(self):
        self.assertEqual(self.read(None, kind="missing"), {"kind": "disappeared"})
        for kind in ("other", "too_big", "unheard-of"):
            with self.subTest(kind):
                self.assertEqual(self.read(None, kind=kind), {"kind": "malformed"})
        self.assertEqual(self.read(None), {"kind": "malformed"})

    def test_bytes_that_are_not_one_whole_json_outcome_are_malformed(self):
        header = json.dumps(record()["header"])
        for label, data in {
            "empty": b"",
            "cut off": self.good()[:-5],
            "not utf-8": b"\xff\xfe{}",
            "text": b"hello",
            "a list": b"[]",
            "a number": b"1",
            "two documents": self.good() + self.good(),
            "no header": b'{"receipt": {}}',
            "header not an object": b'{"header": 1}',
            "duplicate key": b'{"header": {"a": 1, "a": 2}}',
            "duplicate key deeper": self.good().replace(b'"state"', b'"state": 1, "state"', 1),
            "nan": b'{"header": NaN}',
            "infinity": b'{"header": Infinity}',
            "very deep": b"[" * 100000 + b"]" * 100000,
            "very deep object": b'{"header":' + b'{"a":' * 100000 + b"1" + b"}" * 100000 + b"}",
            "a huge integer": b'{"header": {"record_version": ' + b"9" * 6000 + b"}}",
            "no receipt": f'{{"header": {header}}}'.encode(),
            "receipt not an object": f'{{"header": {header}, "receipt": 5}}'.encode(),
        }.items():
            with self.subTest(label):
                self.assertEqual(self.read(data), {"kind": "malformed"})

    def test_a_file_over_the_cap_is_malformed_and_one_at_it_is_read(self):
        padded = self.good() + b" " * (usage.READ_LIMIT - len(self.good()))
        self.assertEqual(len(padded), usage.READ_LIMIT)
        self.assertEqual(self.read(padded)["kind"], "accepted")
        self.assertEqual(self.read(padded + b" "), {"kind": "malformed"})

    def test_a_record_that_is_not_an_outcome_or_names_another_id_is_malformed(self):
        for label, made in {
            "request record": {
                **record(),
                "header": {**record()["header"], "record_type": "request"},
            },
            "another id": record("other-id"),
        }.items():
            with self.subTest(label):
                self.assertEqual(self.read(json.dumps(made).encode()), {"kind": "malformed"})

    def test_a_record_lacking_a_field_the_counts_need_is_malformed(self):
        paths = [("executor_driver", "tokens_in"), ("executor_driver", "model")]
        paths += [
            ("executor_driver", "executor_driver_name"),
            ("execution", "framework_tokens_out"),
        ]
        paths += [("execution", "closing_tokens_cached"), ("execution", "setup_tokens_in")]
        for group, name in paths:
            with self.subTest(name):
                made = record()
                del made["receipt"][group][name]
                self.assertEqual(self.read(json.dumps(made).encode()), {"kind": "malformed"})
        for group in ("execution", "executor_driver"):
            with self.subTest(group):
                made = record()
                del made["receipt"][group]
                self.assertEqual(self.read(json.dumps(made).encode()), {"kind": "malformed"})

    def test_a_field_that_is_there_but_wrong_is_counted_unusable_not_refused(self):
        made = record(tokens_in=V([1]))
        made["receipt"]["execution"]["setup_tokens_in"] = "not a pair"
        out = usage.report([accepted(made)], {"from": None, "to": None})
        self.assertEqual(out["overall"]["overall"]["tokens_in"]["unusable"], 1)
        self.assertEqual(out["overall"]["setup"]["tokens_in"]["unusable"], 1)

    def test_it_never_raises(self):
        for data in (
            b"\x00" * 10,
            b"{" * 10,
            bytes(range(256)),
            b'{"header": {"record_version": []}}',
        ):
            with self.subTest(data[:8]):
                self.assertIn(self.read(data)["kind"], ("malformed", "unsupported_version"))


class TheCounts(unittest.TestCase):
    def test_every_candidate_is_one_of_four_kinds_and_the_window_splits_the_accepted(self):
        results = [
            accepted(record("a", ended=EARLY)),
            accepted(record("b", ended=MIDDLE)),
            accepted(record("c", ended=NONE)),
            usage.read_result("d", "file", b"junk"),
            usage.read_result("e", "missing", None),
            usage.read_result("f", "file", json.dumps(record("f", version=1)).encode()),
        ]
        out = usage.report(results, {"from": MIDDLE, "to": None})
        self.assertEqual(
            out["counts"],
            {
                "candidates": 6,
                "accepted": 3,
                "unsupported_version": 1,
                "malformed": 1,
                "disappeared": 1,
                "unplaceable": 1,
                "outside_window": 1,
            },
        )
        self.assertEqual(out["overall"]["runs"], 1)
        self.assertEqual(out["window"], {"from": MIDDLE, "to": None})


class TheCommandLine(unittest.TestCase):
    def test_the_usage_form_takes_one_folder_and_each_bound_once_in_any_order(self):
        from shuttle.core import decisions

        self.assertEqual(
            decisions.parse_command_line(["usage", "/r"]),
            {"form": "usage", "records_folder": "/r"},
        )
        self.assertEqual(
            decisions.parse_command_line(["usage", "--to", "B", "/r", "--from", "A"]),
            {"form": "usage", "records_folder": "/r", "from": "A", "to": "B"},
        )
        for argv in (
            ["usage"],
            ["usage", "/a", "/b"],
            ["usage", "/r", "--from"],
            ["usage", "/r", "--from", "A", "--from", "B"],
            ["usage", "/r", "--to", "A", "--to", "B"],
            ["usage", "--from", "A", "--to", "B"],
        ):
            with self.subTest(argv):
                refusal = decisions.parse_command_line(argv)["refusal"]
                self.assertEqual(refusal.count("\n"), 0)
                self.assertIn("usage", refusal)
