import concurrent.futures
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time
import unittest
import uuid

BIN = Path(__file__).resolve().parents[1] / "bin"


class BridgeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.project = self.home / "project"
        self.project.mkdir()
        self.codex, self.claude, self.second = [str(uuid.uuid4()) for _ in range(3)]

    def process(self, session, *args, body="", cwd=None):
        if args[0] == "start" and "--title" not in args:
            args += ("--title", "Project: topic")
        env = dict(os.environ, HOME=str(self.home))
        env.pop("CODEX_THREAD_ID", None)
        env.pop("CLAUDE_CODE_SESSION_ID", None)
        key = "CODEX_THREAD_ID" if session == self.codex else "CLAUDE_CODE_SESSION_ID"
        env[key] = session
        return subprocess.run([BIN / "bridge", *args], input=body, text=True, capture_output=True,
                              cwd=cwd or self.project, env=env, timeout=10)

    def call(self, *args, **kwargs):
        result = self.process(*args, **kwargs)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def denied(self, reason, *args, **kwargs):
        result = self.process(*args, **kwargs)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(reason, result.stderr)
        self.assertEqual(result.stdout, "")

    def test_same_folder_two_sessions(self):
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            a, b = pool.map(lambda peer: self.call(self.codex, "start", "--peer", peer, body=peer),
                            [self.claude, self.second])
        for peer, mine, wrong in [(self.claude, a, b), (self.second, b, a)]:
            self.denied("wrong session", peer, "read", wrong["id"])
            self.denied("wrong session", peer, "send", wrong["id"], "ACK", body="x")
            self.assertEqual([r["id"] for r in self.call(peer, "list")], [mine["id"]])
            for _ in range(2):
                self.assertEqual(self.call(peer, "read", mine["id"])["events"][0]["body"], peer)

    def test_new_desktop_session(self):
        job = self.call(self.codex, "start", body="private")["id"]
        self.denied("Wrong project", self.claude, "join", job, cwd=self.home)
        for _ in range(2):
            candidate = self.call(self.claude, "join", job)
            self.assertNotIn("private", str(candidate))
        self.assertEqual(len(self.call(self.codex, "read", job)["events"]), 2)
        self.denied("wrong session", self.claude, "read", job)
        self.denied("pending candidate", self.codex, "bind", job, self.second)
        self.call(self.codex, "bind", job, self.claude)
        self.denied("closed invitation", self.second, "join", job)
        self.assertEqual(self.call(self.claude, "read", job)["events"][0]["body"], "private")

    def test_new_codex_chat(self):
        start = self.call(self.claude, "start", body="private")
        self.assertIn(f"join {start['id']}", start["invitation"])
        self.call(self.codex, "join", start["id"])
        self.call(self.claude, "bind", start["id"], self.codex)
        self.assertEqual(self.call(self.codex, "read", start["id"])["events"][0]["body"], "private")

    def test_both_directions_and_review(self):
        for owner, worker in [(self.codex, self.claude), (self.claude, self.codex)]:
            start = self.call(owner, "start", "--peer", worker, body="review")
            job = start["id"]
            self.denied("Invalid", owner, "send", job, "ACK", body="x")
            self.denied("Invalid", worker, "send", job, "DONE", body="x")
            self.call(worker, "send", job, "ACK", body="received")
            self.denied("Invalid", worker, "send", job, "ACK", body="duplicate")
            self.call(worker, "send", job, "RUNNING", body="started")
            events = self.call(owner, "wait", job, "--after", str(start["sent_seq"]), "--timeout", "0")
            self.assertEqual([e["kind"] for e in events["events"]], ["ACK", "RUNNING"])
            for sender, kind in [(worker, "BLOCKED"), (owner, "NOTE"), (worker, "RUNNING"),
                                 (worker, "DONE"), (owner, "REWORK"), (worker, "ACK"),
                                 (worker, "RUNNING"),
                                 (worker, "DONE"), (owner, "VERIFIED")]:
                self.call(sender, "send", job, kind, body="evidence")
            self.denied("closed", worker, "send", job, "RUNNING", body="x")

    def test_wait_and_restart(self):
        start = self.call(self.codex, "start", "--peer", self.claude, body="task")
        job = start["id"]
        args = (self.codex, "wait", job, "--after", str(start["sent_seq"]))
        self.assertEqual(self.process(*args, "--timeout", "0").returncode, 2)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            waiter = pool.submit(self.call, *args, "--timeout", "5")
            self.call(self.claude, "send", job, "ACK", body="received")
            self.assertEqual(waiter.result()["state"], "ACK")
        self.call(self.codex, "send", job, "CANCELLED", body="stop")
        self.assertEqual(self.call(self.claude, "read", job)["state"], "CANCELLED")

    def test_waiting_candidate_receives_brief_after_binding(self):
        start = self.call(self.codex, "start", body="private")
        job = start["id"]
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            candidate = pool.submit(self.call, self.claude, "join", job, "--wait", "7")
            events = self.call(self.codex, "wait", job, "--after", str(start["sent_seq"]), "--timeout", "4")
            self.assertEqual(events["events"][0]["body"], self.claude)
            self.call(self.codex, "bind", job, self.claude)
            self.assertEqual(candidate.result()["events"][0]["body"], "private")

    def test_desktop_lease(self):
        a, b = [self.call(self.codex, "start", body="task")["id"] for _ in range(2)]
        self.call(self.codex, "reserve", a)
        self.denied("reserved", self.codex, "reserve", b)
        self.denied("reserved", self.codex, "release", b)
        self.call(self.codex, "release", a)
        self.call(self.codex, "reserve", b)
        self.call(self.codex, "send", b, "CANCELLED", body="closed")
        self.call(self.codex, "reserve", a)

    def notification_fixture(self, exit_code=0):
        fake = self.home / ".agent-bridge/bin/codex-send"
        fake.parent.mkdir(parents=True, exist_ok=True)
        fake.write_text(f'#!/bin/sh\ncat >> calls\necho >> calls\nexit {exit_code}\n')
        fake.chmod(0o700)
        job = self.call(self.codex, "start", "--peer", self.claude, body="review")["id"]
        for kind in ("ACK", "RUNNING"):
            self.call(self.claude, "send", job, kind, body="ok")
        return job

    def test_codex_already_monitoring(self):
        job = self.notification_fixture()
        after = 0
        for kind in ["NOTE"] * 4 + ["DONE"]:
            self.call(self.claude, "send", job, kind, body="milestone")
            events = self.call(self.codex, "wait", job, "--after", str(after), "--timeout", "0")
            after = events["events"][-1]["seq"]
            self.call(self.claude, "notify", job)
        calls = self.project / "calls"
        self.assertEqual(len(calls.read_text().splitlines()) if calls.exists() else 0, 0)

    def test_pending_codex_pointer_covers_newer_events(self):
        job = self.notification_fixture()
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            list(pool.map(lambda _: self.call(self.claude, "notify", job), range(3)))
        self.call(self.claude, "send", job, "NOTE", body="newer")
        self.call(self.claude, "notify", job)
        calls = self.project / "calls"
        self.assertEqual(len(calls.read_text().splitlines()), 1)
        self.call(self.codex, "read", job)
        self.call(self.claude, "notify", job)
        self.assertEqual(len(calls.read_text().splitlines()), 1)
        self.call(self.claude, "send", job, "BLOCKED", body="decision")
        self.call(self.claude, "notify", job)
        self.assertEqual(len(calls.read_text().splitlines()), 2)

    def test_wait_can_win_race_with_notification(self):
        job = self.notification_fixture()
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            notice = pool.submit(self.call, self.claude, "notify", job)
            time.sleep(.25)
            self.call(self.codex, "wait", job, "--after", "0")
            self.assertEqual(notice.result()["notice"], "seen")
        self.assertFalse((self.project / "calls").exists())

    def test_failed_enqueue_can_retry_but_queued_is_not_a_failure(self):
        job = self.notification_fixture(1)
        self.denied("project", self.claude, "notify", job, cwd=self.home)
        self.assertNotEqual(self.process(self.claude, "notify", job).returncode, 0)
        fake = self.home / ".agent-bridge/bin/codex-send"
        fake.write_text("#!/bin/sh\nexit 4\n")
        self.assertEqual(self.call(self.claude, "notify", job)["notice"], "queued")
        self.assertEqual(self.call(self.claude, "notify", job)["notice"], "pending")

    def test_busy_desktop_has_one_pointer_per_thread_and_job(self):
        job = self.notification_fixture()
        folder = self.home / ".codex"
        folder.mkdir()
        queue = sqlite3.connect(folder / "queue_1.sqlite")
        self.addCleanup(queue.close)
        queue.execute("CREATE TABLE queued_items(thread_id,payload_json)")
        pointer = f"Claude finished: Project: topic. Agent Bridge {job}."
        queue.executemany("INSERT INTO queued_items VALUES(?,?)", [
            (self.codex, pointer), (self.second, pointer), (self.codex, "Agent Bridge other.")])
        queue.commit()
        self.call(self.codex, "read", job)
        self.call(self.claude, "send", job, "NOTE", body="done soon")
        self.assertEqual(self.call(self.claude, "notify", job)["notice"], "pending")
        self.assertFalse((self.project / "calls").exists())
        self.assertEqual(queue.execute("SELECT count(*) FROM queued_items").fetchone()[0], 3)
        queue.execute("DELETE FROM queued_items WHERE thread_id=? AND payload_json=?", (self.codex, pointer))
        queue.commit()
        self.call(self.codex, "read", job)
        self.call(self.claude, "send", job, "DONE", body="ready")
        self.assertEqual(self.call(self.claude, "notify", job)["notice"], "submitted")

    def codex_turn(self, *events):
        log = self.home / f".codex/sessions/2026/12/23/rollout-x-{self.codex}.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a") as file:
            for event in events:
                file.write('{"type":"event_msg","payload":{"type":"%s"}}\n' % event)
        return log

    def wait_for(self, check):
        for _ in range(80):
            if check():
                return
            time.sleep(.1)
        self.fail("condition not met")

    def waiters(self, job):
        return subprocess.run(["pgrep", "-f", f"notify {job} --when-idle"],
                              capture_output=True, text=True).stdout.split()

    def test_busy_codex_that_reads_gets_no_notice(self):
        job = self.notification_fixture()
        self.codex_turn("task_started")
        self.call(self.claude, "send", job, "DONE", body="ready")
        self.assertEqual(self.call(self.claude, "notify", job)["notice"], "waiting")
        self.assertTrue(self.waiters(job))
        self.call(self.codex, "read", job)
        self.call(self.codex, "send", job, "VERIFIED", body="ok")
        self.codex_turn("task_complete")
        self.wait_for(lambda: not self.waiters(job))
        self.assertFalse((self.project / "calls").exists())

    def test_busy_codex_that_ends_without_reading_gets_one_notice(self):
        job = self.notification_fixture()
        self.codex_turn("task_started", "task_complete", "task_started")
        self.call(self.claude, "send", job, "DONE", body="private")
        for _ in range(2):
            self.assertEqual(self.call(self.claude, "notify", job)["notice"], "waiting")
        self.assertFalse((self.project / "calls").exists())
        self.codex_turn("turn_aborted")
        self.wait_for(lambda: not self.waiters(job))
        self.assertEqual((self.project / "calls").read_text().split("\n"),
                         [f"Claude finished: Project: topic. Agent Bridge {job}.", ""])

    def test_crashed_codex_turn_does_not_block_notice(self):
        job = self.notification_fixture()
        log = self.codex_turn("task_started")
        os.utime(log, (time.time() - 1000,) * 2)
        self.assertEqual(self.call(self.claude, "notify", job)["notice"], "submitted")

    def test_title_names_the_work(self):
        for bad in ("", "Agent Bridge setup", "x" * 61):
            self.denied("Name the work", self.codex, "start", "--title", bad, body="task")
        start = self.call(self.codex, "start", "--title", "Checkout: retry payments", body="private")
        self.assertEqual(start["invitation"].splitlines()[0], "Checkout: retry payments")
        self.assertEqual(self.call(self.claude, "join", start["id"])["title"], "Checkout: retry payments")

    def test_existing_database_gains_title(self):
        state = self.home / ".agent-bridge/state"
        state.mkdir(parents=True)
        job = uuid.uuid4().hex
        with sqlite3.connect(state / "bridge.sqlite3") as db:
            db.execute("CREATE TABLE jobs(id TEXT PRIMARY KEY, project TEXT, owner TEXT, "
                       "codex TEXT, claude TEXT, state TEXT)")
            db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?)", (
                job, str(self.project.resolve()), "codex", self.codex, self.claude, "SENT"))
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            rows = list(pool.map(lambda _: self.call(self.claude, "read", job), range(4)))
        self.assertEqual([r["title"] for r in rows], [None] * 4)

    def test_notify_uses_bound_thread_only(self):
        fake = self.home / ".agent-bridge/bin/codex-send"
        fake.parent.mkdir(parents=True)
        fake.write_text('#!/bin/sh\necho "$1" > notice\ncat >> notice\n')
        fake.chmod(0o700)
        job = self.call(self.claude, "start", "--peer", self.codex, body="private")["id"]
        unbound = self.call(self.codex, "start", body="pending")["id"]
        self.denied("paired Claude", self.codex, "notify", unbound)
        self.assertFalse((self.project / "notice").exists())
        self.call(self.claude, "notify", job)
        notice = (self.project / "notice").read_text()
        self.assertEqual(notice.splitlines()[0], self.codex)
        self.assertIn(job, notice)
        self.assertNotIn("private", notice)
        self.assertEqual(self.call(self.claude, "read", job)["state"], "SENT")

    def test_claude_queued_delivery_and_explicit_receipt(self):
        start = self.call(self.codex, "start", "--peer", self.claude, body="private")
        job, seq = start["id"], str(start["sent_seq"])
        for _ in range(2):
            self.assertEqual(self.call(self.codex, "notify", job)["notice"], "queued")
        self.denied("delivery", self.claude, "received", job, "--seq", seq)
        delivery = self.call(self.claude, "listen", job, "--timeout", "1")
        self.assertEqual(delivery["seq"], int(seq))
        self.assertNotIn("private", str(delivery))
        self.assertEqual(self.call(self.codex, "notify", job)["notice"], "delivered")
        self.denied("delivery", self.claude, "received", job, "--seq", str(int(seq)+1))
        for _ in range(2):
            self.call(self.claude, "received", job, "--seq", seq)
        self.assertEqual(self.call(self.codex, "notify", job)["notice"], "received")
        result = self.call(self.codex, "wait", job, "--after", seq, "--timeout", "0")
        self.assertEqual([e["kind"] for e in result["events"]], ["RECEIVED"])
        self.assertEqual(result["state"], "SENT")
        self.assertEqual(self.process(self.claude, "listen", job, "--timeout", "0").returncode, 2)

    def test_bound_listener_is_exclusive_and_local(self):
        job = self.call(self.codex, "start", "--peer", self.claude, body="private")["id"]
        self.denied("wrong session", self.second, "listen", job)
        self.denied("Claude session", self.codex, "listen", job)
        self.denied("project", self.claude, "listen", job, cwd=self.home)
        self.denied("project", self.codex, "notify", job, cwd=self.home)
        self.call(self.claude, "send", job, "ACK", body="ready")
        self.call(self.claude, "send", job, "BLOCKED", body="waiting")
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.call, self.claude, "listen", job, "--timeout", "6")
            for _ in range(30):
                if self.call(self.codex, "read", job).get("claude_notice", {}).get("listening"):
                    break
                time.sleep(.05)
            else:
                self.fail("no listener")
            self.denied("already", self.claude, "listen", job, "--timeout", "0")
            note = self.call(self.codex, "send", job, "NOTE", body="private update")
            self.call(self.codex, "notify", job)
            delivery = future.result()
        self.assertEqual(delivery["seq"], note["sent_seq"])
        self.assertNotIn("private", str(delivery))
        self.assertFalse(self.call(self.codex, "read", job)["claude_notice"]["listening"])
        self.assertEqual(self.call(self.claude, "read", job)["state"], "BLOCKED")
        self.call(self.codex, "send", job, "CANCELLED", body="stop")
        self.denied("closed", self.claude, "listen", job)
        self.denied("closed", self.codex, "notify", job)

    def test_rearm_after_lost_output_and_newer_notice(self):
        start = self.call(self.codex, "start", "--peer", self.claude, body="first")
        job = start["id"]
        self.call(self.codex, "notify", job)
        first = self.call(self.claude, "listen", job, "--timeout", "1")
        retry = self.call(self.claude, "listen", job, "--timeout", "1")
        self.assertEqual(first["seq"], retry["seq"])
        latest = self.call(self.codex, "send", job, "NOTE", body="new")
        self.call(self.codex, "notify", job)
        self.call(self.claude, "received", job, "--seq", str(first["seq"]))
        self.assertEqual(self.call(self.codex, "notify", job)["notice"], "queued")
        second = self.call(self.claude, "listen", job, "--timeout", "1")
        self.assertEqual(second["seq"], latest["sent_seq"])

    def test_expired_lease_and_cancel_during_listen(self):
        job = self.call(self.codex, "start", "--peer", self.claude, body="task")["id"]
        with sqlite3.connect(self.home / ".agent-bridge/state/bridge.sqlite3") as db:
            db.execute("INSERT INTO claude_notice(job,listener,expires) VALUES(?,?,?)",
                       (job, "stopped", time.time()-1))
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.call, self.claude, "listen", job, "--timeout", "6")
            for _ in range(30):
                if self.call(self.codex, "read", job)["claude_notice"]["listening"]:
                    break
                time.sleep(.05)
            else:
                self.fail("stale lease not recovered")
            self.call(self.codex, "send", job, "CANCELLED", body="stop")
            self.assertEqual(future.result(), {"id": job, "state": "CANCELLED"})
        self.assertFalse(self.call(self.codex, "read", job)["claude_notice"]["listening"])

    def test_notifications_do_not_cross_jobs_or_consume_events(self):
        a, b = [self.call(self.codex, "start", "--peer", peer, body="task")["id"]
                for peer in (self.claude, self.second)]
        self.call(self.codex, "notify", a)
        self.assertEqual(self.process(self.second, "listen", b, "--timeout", "0").returncode, 2)
        self.denied("wrong session", self.second, "received", a, "--seq", "1")
        self.denied("Claude session", self.codex, "received", a, "--seq", "1")
        for body in ("one", "two"):
            event = self.call(self.codex, "send", a, "NOTE", body=body)
            self.call(self.codex, "notify", a)
        self.assertEqual(self.call(self.claude, "listen", a)["seq"], event["sent_seq"])
        self.assertEqual([e["body"] for e in self.call(self.claude, "read", a)["events"]],
                         ["task", "one", "two"])


if __name__ == "__main__":
    unittest.main()
