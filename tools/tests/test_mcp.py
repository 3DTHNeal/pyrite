"""`pyrite mcp`: Pyrite's fact checks, and Drillcore's check of docs against code, served to any MCP client over stdio.

The server speaks both eras of the protocol: a legacy client opens with `initialize`, a modern one (2026-07-28) puts its
version in each request's `_meta`. It only reads: no tool writes to the workspace, fetches or runs anything.
"""
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from support import CODE_ROOT, LETTER, LETTER_ROLE, RESUME

from pyrite import __version__, mcp_server, store

MODERN = mcp_server.MODERN_VERSION
VERSION_KEY = "io.modelcontextprotocol/protocolVersion"


def modern(method, params=None, id_=1, version=MODERN):
    params = dict(params or {})
    params["_meta"] = {VERSION_KEY: version, "io.modelcontextprotocol/clientCapabilities": {}}
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params}


def legacy(method, params=None, id_=1):
    message = {"jsonrpc": "2.0", "id": id_, "method": method}
    if params is not None:
        message["params"] = params
    return message


def opened(version="2025-11-25", root=None):
    """A server a legacy client has opened with `initialize`."""
    server = mcp_server.Server(root)
    server.handle(legacy("initialize", {"protocolVersion": version, "capabilities": {},
                                        "clientInfo": {"name": "test", "version": "0"}}))
    server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
    return server


def call(server, name, arguments=None, id_=7):
    return server.handle(legacy("tools/call", {"name": name, "arguments": arguments or {}}, id_))


def snapshot(root: Path) -> dict[str, str]:
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*")) if path.is_file()}


class LegacyLifecycle(unittest.TestCase):
    def test_initialize_echoes_a_version_it_supports(self):
        for version in mcp_server.LEGACY_VERSIONS:
            with self.subTest(version=version):
                reply = mcp_server.Server().handle(legacy("initialize", {"protocolVersion": version, "capabilities": {}}))
                self.assertEqual(reply["id"], 1)
                self.assertEqual(reply["result"]["protocolVersion"], version)

    def test_initialize_answers_an_unknown_version_with_its_latest_legacy_one(self):
        reply = mcp_server.Server().handle(legacy("initialize", {"protocolVersion": "1999-01-01", "capabilities": {}}))
        self.assertEqual(reply["result"]["protocolVersion"], mcp_server.LEGACY_VERSIONS[0])

    def test_initialize_names_the_server_and_offers_tools(self):
        result = mcp_server.Server().handle(legacy("initialize", {"protocolVersion": "2025-11-25"}))["result"]
        self.assertEqual(result["serverInfo"], {"name": "pyrite", "version": __version__})
        self.assertIn("tools", result["capabilities"])
        self.assertIn("check_draft", result["instructions"])

    def test_notifications_get_no_reply(self):
        server = mcp_server.Server()
        for method in ("notifications/initialized", "notifications/cancelled", "notifications/whatever"):
            with self.subTest(method=method):
                self.assertIsNone(server.handle({"jsonrpc": "2.0", "method": method, "params": {}}))

    def test_a_response_from_the_client_gets_no_reply(self):
        self.assertIsNone(mcp_server.Server().handle({"jsonrpc": "2.0", "id": 3, "result": {}}))

    def test_ping_answers_empty(self):
        self.assertEqual(opened().handle(legacy("ping", id_="p"))["result"], {})

    def test_tools_are_listed_in_a_fixed_order_each_with_an_object_schema(self):
        tools = opened().handle(legacy("tools/list"))["result"]["tools"]
        names = [tool["name"] for tool in tools]
        self.assertEqual(names, sorted(names))
        self.assertEqual(set(names), {"check_draft", "check_docs", "explain_sentence", "read_fact_bank"})
        for tool in tools:
            with self.subTest(tool=tool["name"]):
                self.assertEqual(tool["inputSchema"]["type"], "object")
                self.assertTrue(tool["description"])
                self.assertTrue(tool["annotations"]["readOnlyHint"])

    def test_tools_wait_for_initialize_when_no_version_is_given(self):
        reply = mcp_server.Server().handle(legacy("tools/list"))
        self.assertEqual(reply["error"]["code"], mcp_server.INVALID_REQUEST)
        self.assertIn("initialize", reply["error"]["message"])

    def test_a_second_initialize_is_refused(self):
        reply = opened().handle(legacy("initialize", {"protocolVersion": "2024-11-05"}, 2))
        self.assertEqual(reply["error"]["code"], mcp_server.INVALID_REQUEST)

    def test_a_batch_is_taken_on_the_one_version_that_requires_it(self):
        server = opened("2025-03-26")
        replies = server.handle([legacy("ping", id_=1), {"jsonrpc": "2.0", "method": "notifications/x"},
                                 legacy("tools/list", id_=2)])
        self.assertEqual([reply["id"] for reply in replies], [1, 2])
        self.assertIsNone(server.handle([{"jsonrpc": "2.0", "method": "notifications/x"}]))

    def test_legacy_results_carry_no_modern_fields(self):
        result = opened().handle(legacy("tools/list"))["result"]
        self.assertNotIn("resultType", result)


class ModernRequests(unittest.TestCase):
    def test_discover_names_versions_capabilities_and_server(self):
        result = mcp_server.Server().handle(modern("server/discover"))["result"]
        self.assertEqual(result["resultType"], "complete")
        self.assertIn(MODERN, result["supportedVersions"])
        self.assertIn("tools", result["capabilities"])
        self.assertEqual(result["_meta"]["io.modelcontextprotocol/serverInfo"], {"name": "pyrite", "version": __version__})
        self.assertIsInstance(result["ttlMs"], int)
        self.assertIn(result["cacheScope"], ("public", "private"))

    def test_discover_answers_a_probe_with_no_version_too(self):
        result = mcp_server.Server().handle(legacy("server/discover"))["result"]
        self.assertIn(MODERN, result["supportedVersions"])

    def test_an_unsupported_version_is_refused_with_the_supported_ones(self):
        error = mcp_server.Server().handle(modern("tools/list", version="1900-01-01"))["error"]
        self.assertEqual(error["code"], -32022)
        self.assertEqual(error["data"]["requested"], "1900-01-01")
        self.assertIn(MODERN, error["data"]["supported"])

    def test_a_legacy_version_named_in_meta_points_to_initialize_and_isnt_offered_back(self):
        error = mcp_server.Server().handle(modern("tools/list", version="2025-11-25"))["error"]
        self.assertEqual(error["code"], -32022)
        self.assertEqual(error["data"]["supported"], [MODERN])
        self.assertIn("initialize", error["message"])

    def test_a_modern_request_needs_client_capabilities(self):
        request = modern("tools/list")
        del request["params"]["_meta"]["io.modelcontextprotocol/clientCapabilities"]
        self.assertEqual(mcp_server.Server().handle(request)["error"]["code"], mcp_server.INVALID_PARAMS)

    def test_a_version_that_isnt_text_is_invalid_params(self):
        error = mcp_server.Server().handle(modern("tools/list", version=20260728))["error"]
        self.assertEqual(error["code"], mcp_server.INVALID_PARAMS)

    def test_tools_list_needs_no_handshake_and_is_cacheable(self):
        result = mcp_server.Server().handle(modern("tools/list"))["result"]
        self.assertEqual(result["resultType"], "complete")
        self.assertTrue(result["tools"])
        self.assertIsInstance(result["ttlMs"], int)
        self.assertEqual(result["cacheScope"], "private")

    def test_a_tool_call_works_statelessly(self):
        result = mcp_server.Server().handle(modern("tools/call", {"name": "explain_sentence",
                                                                  "arguments": {"sentence": "Shipped firmware."}}))["result"]
        self.assertEqual(result["resultType"], "complete")
        self.assertFalse(result["isError"])

    def test_ping_was_removed_from_the_modern_protocol(self):
        self.assertEqual(mcp_server.Server().handle(modern("ping"))["error"]["code"], mcp_server.METHOD_NOT_FOUND)


class BadMessages(unittest.TestCase):
    def test_a_batch_is_refused(self):
        reply = opened().handle([legacy("ping")])
        self.assertEqual(reply["error"]["code"], mcp_server.INVALID_REQUEST)
        self.assertIsNone(reply["id"])

    def test_a_message_without_jsonrpc_2_is_refused(self):
        reply = opened().handle({"id": 1, "method": "ping"})
        self.assertEqual(reply["error"]["code"], mcp_server.INVALID_REQUEST)

    def test_an_id_must_be_text_or_a_whole_number(self):
        for id_ in (True, 1.5, {"a": 1}, [1]):
            with self.subTest(id=id_):
                reply = opened().handle(legacy("ping", id_=id_))
                self.assertEqual(reply["error"]["code"], mcp_server.INVALID_REQUEST)
                self.assertIsNone(reply["id"])

    def test_a_request_with_no_method_gets_an_error_not_silence(self):
        for message in ({"jsonrpc": "2.0", "id": 2, "method": 5}, {"jsonrpc": "2.0", "id": 3}):
            with self.subTest(message=message):
                reply = opened().handle(message)
                self.assertEqual((reply["id"], reply["error"]["code"]), (message["id"], mcp_server.INVALID_REQUEST))

    def test_a_malformed_notification_still_gets_no_reply(self):
        self.assertIsNone(opened().handle({"method": "notifications/initialized"}))

    def test_a_bug_in_handling_is_an_internal_error_and_the_server_goes_on(self):
        server = opened()
        with unittest.mock.patch.object(server, "_listed", side_effect=KeyError("x")), \
                unittest.mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(server.handle(legacy("tools/list"))["error"]["code"], mcp_server.INTERNAL_ERROR)
        self.assertIn("result", server.handle(legacy("ping")))

    def test_params_must_be_an_object(self):
        reply = opened().handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": [1]})
        self.assertEqual(reply["error"]["code"], mcp_server.INVALID_PARAMS)

    def test_an_unknown_method_is_method_not_found(self):
        self.assertEqual(opened().handle(legacy("resources/list"))["error"]["code"], mcp_server.METHOD_NOT_FOUND)

    def test_an_unknown_tool_is_invalid_params(self):
        self.assertEqual(call(opened(), "apply_to_job")["error"]["code"], mcp_server.INVALID_PARAMS)

    def test_a_tool_name_must_be_text(self):
        reply = opened().handle(legacy("tools/call", {"name": ["check_draft"], "arguments": {}}))
        self.assertEqual(reply["error"]["code"], mcp_server.INVALID_PARAMS)

    def test_bad_arguments_come_back_as_a_tool_error_the_model_can_fix(self):
        server = opened()
        for arguments, says in (({}, "text"),
                                ({"text": 5}, "text"),
                                ({"text": "x", "kind": "memo"}, "kind"),
                                ({"text": "x", "colour": "red"}, "colour"),
                                ({"text": "x" * (mcp_server.MAX_DRAFT + 1)}, "text"),
                                ({"text": "x", "posting": "x" * (mcp_server.MAX_TEXT + 1)}, "posting")):
            with self.subTest(arguments=str(arguments)[:40]):
                result = call(server, "check_draft", arguments)["result"]
                self.assertTrue(result["isError"])
                self.assertIn(says, result["content"][0]["text"])

    def test_arguments_must_be_an_object(self):
        result = opened().handle(legacy("tools/call", {"name": "read_fact_bank", "arguments": "all"}))
        self.assertTrue(result["result"]["isError"])

    def test_a_failing_tool_says_so_without_a_traceback(self):
        server = opened()
        server.tools = {**server.tools, "read_fact_bank": server.tools["read_fact_bank"]._replace(run=lambda args: 1 / 0)}
        with unittest.mock.patch("sys.stderr", io.StringIO()):
            result = call(server, "read_fact_bank")["result"]
        self.assertTrue(result["isError"])
        self.assertNotIn("Traceback", result["content"][0]["text"])
        self.assertIn("ZeroDivisionError", result["content"][0]["text"])


class FactTools(unittest.TestCase):
    def setUp(self):
        self.server = opened()

    def test_a_draft_held_to_the_fact_bank_passes(self):
        result = call(self.server, "check_draft", {"text": RESUME, "kind": "resume"})["result"]
        self.assertFalse(result["isError"])
        self.assertTrue(result["structuredContent"]["passed"], result["structuredContent"])
        self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])

    def test_a_number_the_fact_bank_lacks_fails(self):
        found = call(self.server, "check_draft", {"text": RESUME.replace("1,400", "2,400"), "kind": "resume"})["result"]
        self.assertFalse(found["isError"])
        self.assertFalse(found["structuredContent"]["passed"])
        self.assertTrue(any("2400" in error for error in found["structuredContent"]["errors"]))

    def test_an_empty_draft_fails(self):
        for text in ("", "  \n\t "):
            for kind in ("resume", "letter", "answer"):
                with self.subTest(text=text, kind=kind):
                    found = call(self.server, "check_draft", {"text": text, "kind": kind})["result"]["structuredContent"]
                    self.assertFalse(found["passed"])

    def test_errors_are_capped_and_say_how_many_more(self):
        with unittest.mock.patch.object(mcp_server.checks, "check_text", return_value=([f"e{n}" for n in range(500)], [])):
            found = call(self.server, "check_draft", {"text": "Wrote firmware.", "kind": "answer"})["result"]
        errors = found["structuredContent"]["errors"]
        self.assertEqual(len(errors), mcp_server.MAX_FINDINGS + 1)
        self.assertIn("300 more", errors[-1])

    def test_the_fictional_example_says_it_is_one(self):
        with unittest.mock.patch.object(store, "IS_EXAMPLE", True):
            for name, arguments in (("read_fact_bank", {}), ("check_draft", {"text": "Wrote firmware."}),
                                    ("explain_sentence", {"sentence": "Wrote firmware."})):
                with self.subTest(tool=name):
                    self.assertIn("fictional example", call(self.server, name, arguments)["result"]["structuredContent"]["workspace"])
        self.assertNotIn("workspace", call(self.server, "read_fact_bank")["result"]["structuredContent"])

    def test_a_letter_may_name_its_company_and_role(self):
        company, title = LETTER_ROLE
        found = call(self.server, "check_draft", {"text": LETTER, "kind": "letter", "company": company, "title": title})
        self.assertTrue(found["result"]["structuredContent"]["passed"], found["result"]["structuredContent"])

    def test_a_letter_or_an_answer_may_name_the_jobs_own_town_when_told_it(self):
        """#910: the dashboard's check knows where the job is, and an agent's was never told."""
        company, title = LETTER_ROLE
        about = {"company": company, "title": title}
        letter = LETTER.replace("\nSincerely", "\nI live in Duluth.\n\nSincerely")
        self.assertNotEqual(letter, LETTER)
        for draft in ({"text": "I live in Duluth.", "kind": "answer"}, {"text": letter, "kind": "letter"}):
            for location, named in ((None, True), ("Duluth, MN", False), ("Fargo, ND", True)):
                with self.subTest(kind=draft["kind"], location=location):
                    where = {} if location is None else {"location": location}
                    found = call(self.server, "check_draft", {**draft, **about, **where})["result"]
                    self.assertFalse(found["isError"], found)
                    said = found["structuredContent"]["errors"] + found["structuredContent"]["warnings"]
                    self.assertEqual(any("Duluth" in each for each in said), named, said)

    def test_explain_names_a_term_on_do_not_use(self):
        confidential = store.load_config()["guard"]["forbidden"][0]
        found = call(self.server, "explain_sentence", {"sentence": f"Led the {confidential} launch."})["result"]
        seen = found["structuredContent"]
        self.assertTrue(seen["blocked"])
        self.assertEqual(seen["hits"][0]["words"], confidential)
        self.assertEqual(seen["hits"][0]["list"], "Do not use")

    def test_explain_passes_a_plain_sentence(self):
        seen = call(self.server, "explain_sentence", {"sentence": "Wrote firmware."})["result"]["structuredContent"]
        self.assertEqual(seen, {"blocked": False, "hits": [], "covers": mcp_server.EXPLAIN_COVERS})

    def test_read_fact_bank_gives_the_file_as_it_is(self):
        result = call(self.server, "read_fact_bank")["result"]["structuredContent"]
        self.assertEqual(result["path"], "profile/facts.md")
        self.assertEqual(result["text"], (store.ROOT / "profile" / "facts.md").read_text(encoding="utf-8"))

    def test_a_workspace_with_no_settings_is_a_tool_error(self):
        with unittest.mock.patch.object(store, "CONFIG_PATH", store.ROOT / "profile" / "missing.toml"):
            result = call(self.server, "check_draft", {"text": "Wrote firmware."})["result"]
        self.assertTrue(result["isError"])
        self.assertIn("missing.toml", result["content"][0]["text"])


class DocsTool(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.code = self.root / "code"
        self.code.mkdir()
        (self.code / "tool.py").write_text("def scale(value, factor=2):\n    return value * factor\n", encoding="utf-8")
        self.server = opened(root=self.root)

    def test_a_wrong_default_fails(self):
        found = call(self.server, "check_docs", {"docs": "Call `scale(value, factor=3)` to scale.\n",
                                                 "code_folder": str(self.code)})["result"]
        self.assertFalse(found["isError"], found)
        report = found["structuredContent"]
        self.assertEqual(report["failed"], 1)
        self.assertEqual(report["findings"][0]["status"], "fail")
        self.assertEqual(report["python_files"], 1)
        self.assertEqual(report["code_folder"], "code")

    def test_a_folder_named_from_where_the_server_started_is_found(self):
        for given in ("code", "./code", "code/../code"):
            with self.subTest(given=given):
                report = call(self.server, "check_docs", {"docs": "`scale(value)`", "code_folder": given})["result"]
                self.assertEqual(report["structuredContent"]["passed"], 1, report)

    def test_a_folder_outside_where_the_server_started_is_refused_before_its_read(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        (Path(outside.name) / "secret.py").write_text("API_KEY = 'sk-live'\n", encoding="utf-8")
        for given in (outside.name, "..", "code/../..", "/"):
            with self.subTest(given=given), unittest.mock.patch.object(mcp_server.codefacts, "read") as read:
                result = call(self.server, "check_docs", {"docs": "`API_KEY = 'x'`", "code_folder": given})["result"]
                self.assertTrue(result["isError"])
                self.assertNotIn("sk-live", json.dumps(result))
                read.assert_not_called()

    def test_another_computers_folder_is_refused_without_touching_it(self):
        for given in ("\\\\host\\share", "//host/share", "\\\\?\\UNC\\host\\share"):
            with self.subTest(given=given), unittest.mock.patch.object(mcp_server.Path, "resolve") as resolve:
                result = call(self.server, "check_docs", {"docs": "`f()`", "code_folder": given})["result"]
                self.assertTrue(result["isError"])
                self.assertIn("another computer", result["content"][0]["text"])
                resolve.assert_not_called()

    def test_a_right_signature_passes(self):
        report = call(self.server, "check_docs", {"docs": "Call `scale(value, factor=2)`.\n",
                                                  "code_folder": str(self.code)})["result"]["structuredContent"]
        self.assertEqual((report["failed"], report["passed"]), (0, 1))
        self.assertEqual(report["findings"], [])

    def test_a_folder_that_isnt_there_is_a_tool_error(self):
        result = call(self.server, "check_docs", {"docs": "`scale()`", "code_folder": str(self.code / "nope")})["result"]
        self.assertTrue(result["isError"])

    def test_a_folder_with_no_python_is_a_tool_error(self):
        empty = self.code / "empty"
        empty.mkdir()
        result = call(self.server, "check_docs", {"docs": "`scale()`", "code_folder": str(empty)})["result"]
        self.assertTrue(result["isError"])
        self.assertIn("no Python", result["content"][0]["text"])


class ReadOnly(unittest.TestCase):
    def test_every_tool_leaves_the_workspace_as_it_was(self):
        before = snapshot(store.ROOT)
        with tempfile.TemporaryDirectory() as code:
            server = opened(root=Path(code))
            (Path(code) / "a.py").write_text("def f(x):\n    return x\n", encoding="utf-8")
            for name, arguments in (("check_draft", {"text": RESUME}), ("check_draft", {"text": LETTER, "kind": "letter"}),
                                    ("explain_sentence", {"sentence": "Built robots."}), ("read_fact_bank", {}),
                                    ("check_docs", {"docs": "`f(x)`", "code_folder": code})):
                self.assertFalse(call(server, name, arguments)["result"]["isError"], name)
        self.assertEqual(snapshot(store.ROOT), before)


class Stdio(unittest.TestCase):
    def serve(self, lines: list[bytes], server=None) -> list[dict]:
        out = io.BytesIO()
        with unittest.mock.patch("sys.stderr", io.StringIO()):
            mcp_server.serve(io.BytesIO(b"".join(lines)), out, server or mcp_server.Server())
        return [json.loads(line) for line in out.getvalue().decode("utf-8").splitlines()]

    @staticmethod
    def line(message) -> bytes:
        return json.dumps(message).encode("utf-8") + b"\n"

    def test_one_reply_per_request_none_for_notifications_and_blank_lines(self):
        replies = self.serve([self.line(legacy("initialize", {"protocolVersion": "2025-11-25"})), b"\n", b"  \r\n",
                              self.line({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                              self.line(legacy("tools/list", id_=2))])
        self.assertEqual([reply["id"] for reply in replies], [1, 2])

    def test_bad_json_and_bad_utf8_are_parse_errors_and_the_stream_goes_on(self):
        replies = self.serve([b"{not json\n", b"\xff\xfe\n", self.line(modern("server/discover", id_=3))])
        self.assertEqual([reply.get("error", {}).get("code") for reply in replies], [-32700, -32700, None])
        self.assertEqual(replies[2]["id"], 3)

    def test_deep_nesting_is_a_parse_error_not_a_crash(self):
        replies = self.serve([b"[" * 100_000 + b"]" * 100_000 + b"\n", self.line(modern("server/discover", id_=4))])
        # Python 3.13 and earlier can't read it, a parse error; 3.14 can, and it's then a batch, which isn't taken.
        self.assertIn(replies[0]["error"]["code"], (mcp_server.PARSE_ERROR, mcp_server.INVALID_REQUEST))
        self.assertEqual(replies[1]["id"], 4)

    def test_an_overlong_line_is_refused_and_skipped(self):
        with unittest.mock.patch.object(mcp_server, "MAX_LINE", 1000):
            replies = self.serve([b'{"jsonrpc": "2.0", "id": 1, "method": "ping", "x": "' + b"a" * 5000 + b'"}\n',
                                  self.line(modern("server/discover", id_=5))])
        self.assertEqual(replies[0]["error"]["code"], mcp_server.INVALID_REQUEST)
        self.assertIsNone(replies[0]["id"])
        self.assertEqual(replies[1]["id"], 5)

    def test_what_a_tool_prints_never_reaches_the_protocol_stream(self):
        server = opened()
        noisy = server.tools["read_fact_bank"]

        def chatty(args):
            print("chatter on stdout")
            return noisy.run(args)

        server.tools = {**server.tools, "read_fact_bank": noisy._replace(run=chatty)}
        # sys.stdout writes into the very stream the replies go to, as it does in the real process, so a print the
        # server failed to move would land between them.
        out = io.BytesIO()
        text = io.TextIOWrapper(out, encoding="utf-8", write_through=True)
        with unittest.mock.patch("sys.stdout", text), unittest.mock.patch("sys.stderr", io.StringIO()):
            mcp_server.serve(io.BytesIO(self.line(legacy("tools/call", {"name": "read_fact_bank"}, 9))), out, server)
        lines = out.getvalue().decode("utf-8").splitlines()
        self.assertEqual(len(lines), 1, lines[:2])
        self.assertFalse(json.loads(lines[0])["result"]["isError"])

    def test_a_lone_surrogate_is_echoed_not_fatal(self):
        server = opened()
        replies = self.serve([b'{"jsonrpc": "2.0", "id": "\\ud800", "method": "ping"}\n',
                              b'{"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "check_draft", '
                              b'"arguments": {"text": "Zork\\ud800Bar", "kind": "answer"}}}\n',
                              self.line(legacy("ping", id_=3))], server)
        self.assertEqual([reply["id"] for reply in replies], ["\ud800", 2, 3])

    def test_non_ascii_text_round_trips(self):
        replies = self.serve([self.line(modern("tools/call", {"name": "explain_sentence",
                                                              "arguments": {"sentence": "Café — naïve 東京"}}))])
        self.assertFalse(replies[0]["result"]["isError"])

    def test_the_command_serves_over_real_pipes(self):
        messages = [legacy("initialize", {"protocolVersion": "2025-06-18"}),
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    legacy("tools/call", {"name": "explain_sentence", "arguments": {"sentence": "Built robots."}}, 2)]
        done = subprocess.run([sys.executable, str(CODE_ROOT / "tools" / "pyrite.py"), "mcp"],
                              input="".join(json.dumps(m) + "\n" for m in messages).encode("utf-8"),
                              capture_output=True, timeout=120, env={**os.environ, "PYTHONIOENCODING": "cp1252"})
        self.assertEqual(done.returncode, 0, done.stderr)
        replies = [json.loads(line) for line in done.stdout.decode("utf-8").splitlines()]
        self.assertEqual([reply["id"] for reply in replies], [1, 2])
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertFalse(replies[1]["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
