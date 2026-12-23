# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""The task bot against a fake GitHub: claims, refusals, leases, splits, pull requests, hostile text, failures."""
import datetime
import unittest

import api
import bot
import fake
import rules

CFG = rules.load_config()
BOTNAME = CFG["bot_login"]


class World(unittest.TestCase):
    def setUp(self):
        self.g = fake.Fake()
        self.g.members.add("maint")

    def new(self):
        return bot.Bot(self.g.client(), CFG, now=lambda: self.g.now, log=lambda *a: None, pause=lambda s: None)

    def send(self, issue, login, body, assoc="NONE"):
        """Somebody comments and the workflow for that comment runs."""
        event = self.g.say(issue, login, body, assoc)
        b = self.new()
        b.handle_event(event)
        return b

    def sweep(self):
        b = self.new()
        b.sweep()
        return b

    def task(self, title="A task", files=None, labels=("area: web", "size: small"), **kw):
        body = (f"Do the thing.\n\nFiles: {files}\n" if files else "Do the thing.\n")
        return self.g.add_issue(title, body, labels, **kw)

    def holder(self, n):
        return self.g.issues[n]["assignees"]

    def state(self, n):
        for c in sorted(self.g.bot_comments(n), key=lambda c: c["id"]):
            s = rules.decode_state(c["body"])
            if s is not None:
                return s

    def says(self, n):
        return [c["body"] for c in self.g.bot_comments(n)]

    def reactions(self, event_comment_id):
        return [r[1] for r in self.g.comments[event_comment_id]["reactions"]]

    def writes(self):
        return [x for x in fake.pretty_log(self.g)]


class Claiming(World):
    def test_a_free_task_goes_to_the_first_to_ask(self):
        n = self.task()
        b = self.send(n, "alice", "/claim")
        self.assertEqual(self.holder(n), ["alice"])
        self.assertIn("claimed", self.g.issues[n]["labels"])
        self.assertEqual(self.state(n)["holder"], "alice")
        self.assertEqual(self.b_reaction(n), ["+1"])
        self.assertEqual(len(self.g.bot_comments(n)), 1, "one status comment and nothing else")
        self.assertEqual(b.errors, [])

    def b_reaction(self, n):
        return [r[1] for c in self.g.comments.values() if c["issue"] == n and c["user"]["login"] != BOTNAME for r in c["reactions"]]

    def test_two_claims_in_the_same_second_have_one_winner_whatever_order_the_runs_start_in(self):
        n = self.task(files="stack/http/")
        a = self.g.say(n, "alice", "/claim")
        b = self.g.say(n, "bob", "/claim")
        self.assertLess(a["comment"]["id"], b["comment"]["id"])
        self.assertEqual(a["comment"]["created_at"], b["comment"]["created_at"])
        late = self.new()
        late.handle_event(b)              # bob's run starts first
        early = self.new()
        early.handle_event(a)
        self.assertEqual(self.holder(n), ["alice"], "the earlier comment wins, not the earlier run")
        refusals = [t for t in self.says(n) if "is held by" in t]
        self.assertEqual(len(refusals), 1)
        self.assertIn("@bob", refusals[0])
        self.assertEqual(self.g.comments[b["comment"]["id"]]["reactions"], [(BOTNAME, "confused")])

    def test_a_run_for_a_comment_that_was_done_does_nothing_again(self):
        n = self.task()
        event = self.g.say(n, "alice", "/claim")
        self.new().handle_event(event)
        before = len(self.g.log)
        self.new().handle_event(event)
        self.assertEqual([m for m, _ in self.g.log[before:] if m != "GET"], [])
        self.assertEqual(self.holder(n), ["alice"])

    def test_a_taken_task_says_who_has_it_until_when_and_what_is_free(self):
        n = self.task()
        other = [self.task(f"Free {i}") for i in range(5)]
        self.send(n, "alice", "/claim")
        self.send(n, "bob", "/claim")
        self.assertEqual(self.holder(n), ["alice"])
        text = [t for t in self.says(n) if "@bob" in t][0]
        self.assertIn("alice", text)
        self.assertIn("2027-01-01", text)
        self.assertEqual(len(__import__("re").findall(r"#\d+ \(", text)), 3, "up to three free tasks")
        self.assertNotIn(f"#{n} (", text)
        self.assertTrue(all(f"#{o}" in text for o in other[:3]))

    def test_the_same_person_asking_again_changes_nothing(self):
        n = self.task()
        self.send(n, "alice", "/claim")
        self.send(n, "alice", "/claim")
        self.assertEqual(len(self.g.bot_comments(n)), 1)
        self.assertEqual(self.holder(n), ["alice"])

    def test_a_closed_issue_cannot_be_claimed(self):
        n = self.task(state="closed")
        self.send(n, "alice", "/claim")
        self.assertEqual(self.holder(n), [])
        self.assertIn("closed", self.says(n)[0])

    def test_a_tracking_issue_points_at_its_parts(self):
        t = self.task("Tracking", labels=("tracking",))
        a, c = self.task("Part A"), self.task("Part C")
        self.g.issues[t]["sub"] += [a, c]
        self.send(t, "alice", "/claim")
        self.assertEqual(self.holder(t), [])
        self.assertIn(f"#{a}", self.says(t)[0])

    def test_an_issue_that_has_been_split_is_not_claimable_even_without_the_label(self):
        t = self.task("Was big")
        self.g.issues[t]["sub"].append(self.task("Part"))
        self.send(t, "alice", "/claim")
        self.assertEqual(self.holder(t), [])

    def test_a_blocked_task_is_refused_and_not_planned_does_not_unblock_it(self):
        n, open_b, dropped, done = self.task(), self.task("Open"), self.task("Dropped"), self.task("Done")
        self.g.issues[dropped].update(state="closed", state_reason="not_planned")
        self.g.issues[done].update(state="closed", state_reason="completed")
        self.g.issues[n]["blocked"] += [open_b, dropped, done]
        self.send(n, "alice", "/claim")
        self.assertEqual(self.holder(n), [])
        text = self.says(n)[0]
        self.assertIn(f"#{open_b} (open)", text)
        self.assertIn(f"#{dropped} (closed as not planned)", text)
        self.assertNotIn(f"#{done} (", text)

    def test_a_task_whose_blockers_are_done_can_be_claimed(self):
        n, done = self.task(), self.task("Done")
        self.g.issues[done].update(state="closed", state_reason="completed")
        self.g.issues[n]["blocked"].append(done)
        self.send(n, "alice", "/claim")
        self.assertEqual(self.holder(n), ["alice"])

    def test_somebody_elses_open_pull_request_for_the_task_refuses_the_claim(self):
        n = self.task()
        self.g.add_pr("carol", f"Fixes #{n}")
        self.send(n, "alice", "/claim")
        self.assertEqual(self.holder(n), [])
        self.assertIn("pull request", self.says(n)[0])

    def test_a_long_dead_pull_request_does_not_block(self):
        n = self.task()
        self.g.add_pr("carol", f"Fixes #{n}")
        self.g.advance(days=CFG["pr_quiet_days"] + 1)
        self.send(n, "alice", "/claim")
        self.assertEqual(self.holder(n), ["alice"])

    def test_your_own_pull_request_does_not_block(self):
        n = self.task()
        self.g.add_pr("alice", f"Fixes #{n}")
        self.send(n, "alice", "/claim")
        self.assertEqual(self.holder(n), ["alice"])

    def test_claiming_for_somebody_else_is_refused_and_explained(self):
        n = self.task()
        self.send(n, "alice", "/claim @bob")
        self.assertEqual(self.holder(n), [])
        self.assertIn("/assign @name", self.says(n)[0])

    def test_git_bash_and_rustbot_spellings_claim_too(self):
        a, c = self.task(), self.task()
        self.send(a, "alice", "C:/Program Files/Git/claim")
        self.send(c, "carol", "@rustbot claim")
        self.assertEqual((self.holder(a), self.holder(c)), (["alice"], ["carol"]))

    def test_a_person_who_cannot_be_assigned_gets_an_answer_and_no_claim(self):
        n = self.task()
        event = self.g.say(n, "alice", "/claim")
        self.g.issues[n]["participants"].discard("alice")      # as if GitHub did not know her yet
        self.new().handle_event(event)
        self.assertEqual(self.holder(n), [])
        self.assertIn("cannot assign", self.says(n)[0])
        self.assertIsNone(self.state(n))


class Limits(World):
    def test_a_newcomer_holds_one_task_then_more_after_merged_pull_requests(self):
        a, c, d = self.task(), self.task(), self.task()
        self.send(a, "alice", "/claim")
        self.send(c, "alice", "/claim")
        self.assertEqual(self.holder(c), [])
        self.assertIn("limit for you is 1", [t for t in self.says(c) if "limit" in t][0])
        self.g.merged["alice"] = 1
        self.send(c, "alice", "/claim")
        self.assertEqual(self.holder(c), ["alice"])
        self.send(d, "alice", "/claim")
        self.assertEqual(self.holder(d), [], "two merged-pull-request tier holds two")

    def test_releasing_makes_room(self):
        a, c = self.task(), self.task()
        self.send(a, "alice", "/claim")
        self.send(a, "alice", "/release")
        self.send(c, "alice", "/claim")
        self.assertEqual(self.holder(c), ["alice"])

    def test_a_member_has_a_higher_limit(self):
        ids = [self.task() for _ in range(4)]
        for n in ids:
            self.send(n, "maint", "/claim", assoc="MEMBER")
        self.assertTrue(all(self.holder(n) == ["maint"] for n in ids))

    def test_closed_tasks_do_not_count(self):
        a, c = self.task(), self.task()
        self.send(a, "alice", "/claim")
        self.g.issues[a]["state"] = "closed"
        self.send(c, "alice", "/claim")
        self.assertEqual(self.holder(c), ["alice"])


class Release(World):
    def test_the_holder_releases_and_the_status_comment_is_edited_not_added(self):
        n = self.task()
        self.send(n, "alice", "/claim")
        self.send(n, "alice", "/release")
        self.assertEqual(self.holder(n), [])
        self.assertNotIn("claimed", self.g.issues[n]["labels"])
        self.assertEqual(len(self.g.bot_comments(n)), 1)
        self.assertIn("Free.", self.says(n)[0])

    def test_somebody_else_cannot_release_but_a_member_can(self):
        n = self.task()
        self.send(n, "alice", "/claim")
        self.send(n, "bob", "/release")
        self.assertEqual(self.holder(n), ["alice"])
        self.send(n, "maint", "/release", assoc="MEMBER")
        self.assertEqual(self.holder(n), [])

    def test_releasing_a_free_task_is_explained(self):
        n = self.task()
        self.send(n, "alice", "/release")
        self.assertIn("nothing to release", self.says(n)[0])


class Assigning(World):
    def test_a_member_assigns_somebody_and_replaces_the_holder(self):
        n = self.task()
        self.send(n, "alice", "/claim")
        self.g.members.add("bob")
        self.send(n, "maint", "/assign @bob", assoc="MEMBER")
        self.assertEqual(self.holder(n), ["bob"])
        self.assertEqual(self.state(n)["holder"], "bob")

    def test_a_non_member_cannot_assign(self):
        n = self.task()
        self.send(n, "alice", "/assign @bob")
        self.assertEqual(self.holder(n), [])
        self.assertIn("only a member", self.says(n)[0])

    def test_assigning_somebody_who_cannot_be_assigned_is_said_plainly(self):
        n = self.task()
        self.send(n, "maint", "/assign @stranger", assoc="OWNER")
        self.assertEqual(self.holder(n), [])
        self.assertIn("cannot assign", self.says(n)[0])


class Leases(World):
    def claimed(self, lease=""):
        n = self.task(files="stack/a/")
        self.send(n, "alice", f"/claim {lease}".strip())
        return n

    def test_quiet_for_seven_days_a_reminder_and_three_days_later_it_is_free(self):
        n = self.claimed()
        self.g.advance(days=6)
        self.sweep()
        self.assertEqual(self.holder(n), ["alice"])
        self.assertEqual(len(self.g.bot_comments(n)), 1)
        self.g.advance(days=1)
        self.sweep()
        self.assertEqual(len(self.g.bot_comments(n)), 2, "the status comment and one reminder")
        self.assertIsNotNone(self.state(n)["reminded"])
        self.sweep()
        self.assertEqual(len(self.g.bot_comments(n)), 2, "the reminder is sent once")
        self.g.advance(days=3)
        self.sweep()
        self.assertEqual(self.holder(n), [])
        self.assertNotIn("claimed", self.g.issues[n]["labels"])
        self.assertIn("Free.", [t for t in self.says(n) if "tasks:state" in t][0])
        self.assertEqual(len(self.g.bot_comments(n)), 3, "status, reminder, and one note that it was freed")

    def test_a_comment_of_the_holder_restarts_the_lease(self):
        n = self.claimed()
        self.g.advance(days=6)
        self.g.say(n, "alice", "Still on it")
        self.g.advance(days=6)
        self.sweep()
        self.assertEqual(len(self.g.bot_comments(n)), 1)
        self.g.advance(days=1)
        self.sweep()
        self.assertEqual(len(self.g.bot_comments(n)), 2)

    def test_a_comment_of_somebody_else_is_no_sign_of_life(self):
        n = self.claimed()
        self.g.advance(days=6)
        self.g.say(n, "bob", "Any news?")
        self.g.advance(days=1)
        self.sweep()
        self.assertEqual(len(self.g.bot_comments(n)), 2)

    def test_a_push_to_the_linked_pull_request_counts(self):
        n = self.claimed()
        pr = self.g.add_pr("alice", f"Fixes #{n}")
        self.sweep()
        self.assertEqual(self.state(n)["pr"], pr)
        self.g.advance(days=6)
        self.g.touch_pr(pr)
        self.g.advance(days=6)
        self.sweep()
        self.assertEqual(len(self.g.bot_comments(n)), 1)

    def test_news_after_the_reminder_spends_it(self):
        n = self.claimed()
        self.g.advance(days=7)
        self.sweep()
        self.g.advance(days=1)
        self.g.say(n, "alice", "Sorry, back now")
        self.g.advance(days=2)
        self.sweep()
        self.assertEqual(self.holder(n), ["alice"])
        self.assertIsNone(self.state(n)["reminded"])

    def test_a_shorter_lease_is_kept_and_a_longer_one_is_cut_to_the_default(self):
        n = self.claimed("3d")
        self.assertEqual(self.state(n)["lease"], 3)
        m = self.task()
        self.send(m, "maint", "/claim 30d", assoc="MEMBER")
        self.assertEqual(self.state(m)["lease"], 7)
        self.g.advance(days=3)
        self.sweep()
        self.assertEqual(len(self.g.bot_comments(n)), 2)
        self.g.advance(days=3)
        self.sweep()
        self.assertEqual(self.holder(n), [])

    def test_a_claim_on_an_expired_task_does_not_wait_for_the_scheduled_run(self):
        n = self.claimed()
        self.g.advance(days=11)
        self.send(n, "bob", "/claim")
        self.assertEqual(self.holder(n), ["bob"])
        self.assertEqual(self.state(n)["holder"], "bob")

    def test_a_claim_on_a_quiet_but_not_expired_task_is_still_refused(self):
        n = self.claimed()
        self.g.advance(days=9)
        self.send(n, "bob", "/claim")
        self.assertEqual(self.holder(n), ["alice"])

    def test_somebody_assigned_by_hand_is_left_alone_and_keeps_the_task(self):
        n = self.task()
        self.g.issues[n]["assignees"].append("maint")
        for _ in range(4):
            self.sweep()
            self.g.now += datetime.timedelta(days=10)
        self.assertEqual(self.says(n), [], "no comment on a task that a person gave by hand")
        self.assertNotIn("claimed", self.g.issues[n]["labels"])
        self.assertEqual(self.holder(n), ["maint"])
        self.send(n, "alice", "/claim")
        self.assertEqual(self.holder(n), ["maint"], "it is still held")
        self.send(n, "maint", "/assign @maint", assoc="MEMBER")
        self.assertEqual(self.state(n)["holder"], "maint", "a command starts a lease")

    def test_a_label_taken_off_by_hand_comes_back(self):
        n = self.claimed()
        self.g.issues[n]["labels"].remove("claimed")
        self.sweep()
        self.assertIn("claimed", self.g.issues[n]["labels"])

    def test_somebody_taken_off_by_hand_frees_the_task(self):
        n = self.claimed()
        self.g.issues[n]["assignees"].clear()
        self.sweep()
        self.assertNotIn("claimed", self.g.issues[n]["labels"])
        self.assertIsNone(self.state(n)["holder"])

    def test_a_deleted_status_comment_is_made_again_and_the_claim_survives(self):
        n = self.claimed()
        for c in self.g.bot_comments(n):
            del self.g.comments[c["id"]]
        self.sweep()
        self.assertEqual(self.holder(n), ["alice"])
        self.assertEqual(self.state(n)["holder"], "alice")
        self.assertEqual(len(self.g.bot_comments(n)), 1)

    def test_a_handled_claim_whose_status_comment_was_deleted_is_not_claimed_twice(self):
        n = self.claimed()
        for c in self.g.bot_comments(n):
            del self.g.comments[c["id"]]
        self.sweep()
        self.sweep()
        self.assertEqual(self.holder(n), ["alice"])
        self.assertEqual(len(self.g.bot_comments(n)), 1)


class Warnings(World):
    def test_overlap_with_a_held_task_and_an_open_pull_request_is_a_warning_and_the_claim_stands(self):
        other = self.task("Other", files="stack/http/")
        self.send(other, "bob", "/claim")
        pr = self.g.add_pr("carol", "x", files=["stack/http/server.rs", "README.md"])
        n = self.task("Mine", files="stack/http/, stack/tls/")
        self.send(n, "alice", "/claim")
        self.assertEqual(self.holder(n), ["alice"])
        text = [t for t in self.says(n) if "warning" in t][0]
        self.assertIn(f"task #{other}", text)
        self.assertIn(f"pull request #{pr}", text)
        self.assertIn("claim stands", text)

    def test_no_overlap_no_extra_comment(self):
        self.g.add_pr("carol", "x", files=["docs/a.md"])
        n = self.task(files="stack/http/")
        self.send(n, "alice", "/claim")
        self.assertEqual(len(self.g.bot_comments(n)), 1)

    def test_a_task_without_files_says_so_in_its_status_comment(self):
        n = self.task()
        self.send(n, "alice", "/claim")
        self.assertIn("no `Files:` line", self.says(n)[0])

    def test_your_own_pull_request_is_not_an_overlap(self):
        self.g.add_pr("alice", "x", files=["stack/http/a.rs"])
        n = self.task(files="stack/http/")
        self.send(n, "alice", "/claim")
        self.assertEqual(len(self.g.bot_comments(n)), 1)


class Splitting(World):
    LIST = "/split\n- Parse the head | files: stack/http/head.rs | size: small\n- Parse the body | files: stack/http/body.rs, @x/y | after: 1\n- Test both | after: 1, 2, #{other}\n"

    def parent(self, **kw):
        return self.task("A big task", files="stack/http/", milestone="Core: x", **kw)

    def test_a_member_splits_into_sub_issues_with_blockers(self):
        p = self.parent()
        other = self.task("Elsewhere")
        self.send(p, "maint", self.LIST.format(other=other), assoc="MEMBER")
        kids = self.g.issues[p]["sub"]
        self.assertEqual(len(kids), 3)
        k1, k2, k3 = kids
        self.assertEqual(self.g.issues[k2]["blocked"], [k1])
        self.assertEqual(self.g.issues[k3]["blocked"], [k1, k2, other])
        self.assertIn("area: web", self.g.issues[k1]["labels"])
        self.assertIn("size: small", self.g.issues[k1]["labels"])
        self.assertIn("Files: stack/http/head.rs", self.g.issues[k1]["body"])
        self.assertIn(" into #", [t for t in self.says(p) if "Split" in t][0])

    def test_a_new_contributor_with_a_merged_pull_request_may_split(self):
        p = self.parent()
        self.g.merged["alice"] = 1
        self.send(p, "alice", "/split\n- One\n- Two")
        self.assertEqual(len(self.g.issues[p]["sub"]), 2)

    def test_somebody_without_one_waits_for_a_member_who_confirms(self):
        p = self.parent()
        event = self.g.say(p, "alice", "/split\n- One\n- Two")
        self.new().handle_event(event)
        self.assertEqual(self.g.issues[p]["sub"], [])
        self.assertIn("confirm", self.says(p)[0])
        self.send(p, "bob", "/split confirm")
        self.assertEqual(self.g.issues[p]["sub"], [], "a non-member cannot confirm")
        self.send(p, "maint", "/split confirm", assoc="MEMBER")
        self.assertEqual(len(self.g.issues[p]["sub"]), 2)
        self.send(p, "maint", "/split confirm", assoc="MEMBER")
        self.assertEqual(len(self.g.issues[p]["sub"]), 2, "confirming twice makes no more parts")

    def test_an_issue_of_somebody_else_with_the_hidden_line_is_not_taken_for_a_part(self):
        p = self.parent()
        event = self.g.say(p, "alice", "/split\n- One\n- Two")
        self.new().handle_event(event)
        cid = event["comment"]["id"]
        forged = self.g.add_issue("Not a part", f"<!-- tasks:part parent={p} cid={cid} n=1 -->", user="mallory")
        self.send(p, "maint", "/split confirm", assoc="MEMBER")
        self.assertEqual(len(self.g.issues[p]["sub"]), 2)
        self.assertNotIn(forged, self.g.issues[p]["sub"])

    def test_a_list_edited_after_the_member_was_asked_is_not_confirmed(self):
        p = self.parent()
        event = self.g.say(p, "alice", "/split\n- One\n- Two")
        self.new().handle_event(event)
        self.g.comments[event["comment"]["id"]]["body"] = "/split\n- Something else entirely"
        self.send(p, "maint", "/split confirm", assoc="MEMBER")
        self.assertEqual(self.g.issues[p]["sub"], [])
        self.assertIn("changed", self.says(p)[-1])

    def test_a_member_who_holds_a_task_splits_it_and_keeps_one_part(self):
        p = self.parent()
        self.send(p, "maint", "/claim", assoc="MEMBER")
        self.send(p, "maint", "/split keep 2\n- One\n- Two\n- Three", assoc="MEMBER")
        k = self.g.issues[p]["sub"]
        self.assertEqual(self.holder(p), [])
        self.assertEqual(self.holder(k[1]), ["maint"])
        self.assertEqual(self.holder(k[0]), [])
        self.assertEqual(self.state(k[1])["holder"], "maint")

    def test_a_holder_whom_github_cannot_assign_yet_is_told_to_claim_the_part(self):
        p = self.parent()
        self.g.merged["alice"] = 1
        self.send(p, "alice", "/claim")
        self.send(p, "alice", "/split keep 2\n- One\n- Two")
        k = self.g.issues[p]["sub"]
        self.assertEqual(self.holder(p), [])
        self.assertEqual(self.holder(k[1]), [])
        self.assertIn("comment `/claim` there", [t for t in self.says(p) if "Split" in t][0])
        self.send(k[1], "alice", "/claim")
        self.assertEqual(self.holder(k[1]), ["alice"])

    def test_only_the_holder_or_a_member_may_keep_a_part(self):
        p = self.parent()
        self.g.merged["bob"] = 3
        self.send(p, "bob", "/split keep 1\n- One\n- Two")
        self.assertEqual(self.g.issues[p]["sub"], [])

    def test_bad_lists_create_nothing_and_say_why(self):
        p = self.parent()
        for text in ("/split", "/split\n- a | after: 1", "/split\n- a | colour: red", "/split\n" + "\n".join(f"- p{i}" for i in range(11))):
            self.send(p, "maint", text, assoc="MEMBER")
        self.assertEqual(self.g.issues[p]["sub"], [])
        self.assertEqual(sum(1 for i in self.g.issues.values() if "Split from" in i["body"]), 0)
        self.assertEqual(len([t for t in self.says(p) if "@maint" in t]), 4)

    def test_mentions_and_references_in_a_list_ping_and_close_nothing(self):
        p = self.parent()
        self.send(p, "maint", "/split\n- @everyone fix #1 now https://github.com/o/r/issues/2 | files: @a/b, ../x\n- Fixes #3 `rm -rf`", assoc="MEMBER")
        for k in self.g.issues[p]["sub"]:
            i = self.g.issues[k]
            text = (i["title"] + "\n" + i["body"]).replace(f"Split from #{p}.", "")
            self.assertNotRegex(text, r"@[A-Za-z]")
            self.assertNotRegex(text, r"#\d")
            self.assertNotIn("github.com", text)
        self.assertNotRegex("\n".join(self.says(p)), r"@everyone")

    def test_an_error_in_the_middle_leaves_the_parts_that_exist_and_the_next_run_finishes_it(self):
        p = self.parent()
        event = self.g.say(p, "maint", "/split\n- One\n- Two\n- Three", assoc="MEMBER")
        self.g.fail("POST", r"/issues$", 502, times=1, skip=1)     # the second part cannot be made
        b = self.new()
        b.attempt("event", b.handle_event, event)
        self.assertEqual(len(b.errors), 1)
        self.assertEqual(len(self.g.issues[p]["sub"]), 1)
        self.assertEqual(self.g.comments[event["comment"]["id"]]["reactions"], [], "not done, so not acknowledged")
        s = self.sweep()
        self.assertEqual(s.errors, [])
        self.assertEqual(len(self.g.issues[p]["sub"]), 3)
        self.assertEqual(len({i["title"] for i in self.g.issues.values() if "Split from" in i["body"]}), 3, "no part twice")

    def test_a_part_made_but_not_linked_is_linked_by_the_next_run(self):
        p = self.parent()
        event = self.g.say(p, "maint", "/split\n- One\n- Two", assoc="MEMBER")
        self.g.fail("POST", r"/sub_issues$", 500, times=1, skip=1)
        b = self.new()
        b.attempt("event", b.handle_event, event)
        self.assertEqual(len(b.errors), 1)
        self.sweep()
        self.assertEqual(len(self.g.issues[p]["sub"]), 2)
        self.assertEqual(sum(1 for i in self.g.issues.values() if "Split from" in i["body"]), 2)

    def test_more_than_a_hundred_sub_issues_is_refused(self):
        p = self.parent()
        self.g.issues[p]["sub"] = [self.task(f"s{i}") for i in range(99)]
        self.send(p, "maint", "/split\n- One\n- Two", assoc="MEMBER")
        self.assertIn("100 sub-issues", self.says(p)[0])


class Hostile(World):
    def test_a_human_cannot_forge_the_hidden_state(self):
        n = self.task()
        forged = rules.encode_state(rules.new_state("mallory", self.g.now, 7))
        self.g.say(n, "mallory", f"look\n{forged}")
        self.g.say(n, "mallory", f"<!-- tasks:state {{\"v\":1,\"holder\":null}} -->")
        self.sweep()
        self.send(n, "alice", "/claim")
        self.assertEqual(self.holder(n), ["alice"])
        self.assertEqual(self.state(n)["holder"], "alice")

    def test_a_forged_free_state_does_not_free_a_held_task(self):
        n = self.task()
        self.send(n, "alice", "/claim")
        self.g.say(n, "mallory", rules.encode_state(rules.FREE_STATE))
        self.send(n, "bob", "/claim")
        self.assertEqual(self.holder(n), ["alice"])

    def test_the_comment_of_another_bot_is_not_believed_either(self):
        n = self.task()
        cid = self.g.from_bot(n, rules.encode_state(rules.new_state("mallory", self.g.now, 7)))
        self.g.comments[cid]["user"] = {"login": "dependabot[bot]", "type": "Bot"}
        self.send(n, "alice", "/claim")
        self.assertEqual(self.holder(n), ["alice"])

    def test_html_comments_and_shell_characters_in_a_command_are_only_text(self):
        n = self.task()
        self.send(n, "alice", "/claim $(rm -rf /) `id` ; echo <!-- x --> ${{ secrets.X }} ../../")
        self.assertEqual(self.holder(n), ["alice"])
        self.assertEqual(self.b_comment_count(n), 1)

    def b_comment_count(self, n):
        return len(self.g.bot_comments(n))

    def test_a_huge_comment_is_handled(self):
        n = self.task()
        self.send(n, "alice", "/claim " + "x" * 2_000_000)
        self.assertEqual(self.holder(n), ["alice"])

    def test_a_task_body_that_imitates_files_in_a_comment_does_not_count(self):
        n = self.task()
        self.g.issues[n]["body"] = "<!-- Files: stack/http/ -->\nNo files here."
        other = self.task(files="stack/http/")
        self.send(other, "bob", "/claim")
        self.send(n, "alice", "/claim")
        self.assertEqual(len(self.g.bot_comments(n)), 1, "no overlap was found, because there are no files")

    def test_bots_are_ignored_and_the_bot_cannot_answer_itself(self):
        n = self.task()
        event = self.g.say(n, "dependabot[bot]", "/claim", kind="Bot")
        before = len(self.g.log)
        self.new().handle_event(event)
        self.assertEqual(self.g.log[before:], [])
        self.assertEqual(self.holder(n), [])
        self.assertEqual(self.says(n), [])
        self.send(n, "bob", "/claim")                            # a refusal is written for bob
        for _ in range(2):
            for c in list(self.g.bot_comments(n)):
                self.assertIsNone(rules.parse_command(c["body"]), "no text of the bot is a command")
                event = {"action": "created", "issue": self.g.view_issue(self.g.issues[n]), "comment": self.g.view_comment(c)}
                before = len(self.g.log)
                self.new().handle_event(event)
                self.assertEqual(self.g.log[before:], [], "an event from the bot makes no request at all")

    def test_every_text_the_bot_can_write_is_harmless_when_it_is_read_back(self):
        p = self.task(files="a/", labels=("tracking",))
        self.g.issues[p]["sub"].append(self.task("Part"))
        n = self.task(files="a/")
        self.g.add_pr("carol", "x", files=["a/b"])
        for who, text in (("alice", "/claim"), ("bob", "/claim"), ("bob", "/release"), ("bob", "/assign @alice"), ("alice", "/claim @bob"),
                          ("bob", "/split"), ("bob", f"/claim")):
            self.send(n, who, text)
            self.send(p, who, text)
        self.g.advance(days=8)
        self.sweep()
        self.g.advance(days=4)
        self.sweep()
        for c in self.g.comments.values():
            if c["user"]["login"] == BOTNAME:
                self.assertIsNone(rules.parse_command(c["body"]), c["body"][:60])
                self.assertFalse(c["body"].lstrip().startswith("/"))

    def test_a_comment_on_a_pull_request_is_ignored(self):
        pr = self.g.add_pr("carol", "x")
        event = self.g.say(pr, "alice", "/claim")
        before = len(self.g.log)
        self.new().handle_event(event)
        self.assertEqual([m for m, _ in self.g.log[before:] if m != "GET"], [])
        self.assertEqual(self.holder(pr), [])


class Failures(World):
    def test_a_failed_reaction_is_retried_by_the_sweep_without_a_second_answer(self):
        n = self.task()
        self.send(n, "alice", "/claim")
        event = self.g.say(n, "bob", "/claim")
        self.g.fail("POST", r"/reactions$", 500, times=1)
        b = self.new()
        b.attempt("event", b.handle_event, event)
        self.assertEqual(len(b.errors), 1)
        self.assertEqual(len([t for t in self.says(n) if "@bob" in t]), 1)
        self.sweep()
        self.assertEqual(len([t for t in self.says(n) if "@bob" in t]), 1, "the answer is not written twice")
        self.assertEqual(self.g.comments[event["comment"]["id"]]["reactions"], [(BOTNAME, "confused")])

    def test_a_failure_to_assign_leaves_nothing_half_done_and_the_sweep_finishes_the_claim(self):
        n = self.task()
        event = self.g.say(n, "alice", "/claim")
        self.g.fail("POST", r"/assignees$", 503, times=1)
        b = self.new()
        b.attempt("event", b.handle_event, event)
        self.assertEqual(len(b.errors), 1)
        self.assertEqual((self.holder(n), self.state(n)), ([], None))
        self.sweep()
        self.assertEqual(self.holder(n), ["alice"])
        self.assertEqual(self.state(n)["holder"], "alice")

    def test_a_failure_after_assigning_leaves_a_claim_the_sweep_repairs(self):
        n = self.task()
        event = self.g.say(n, "alice", "/claim")
        self.g.fail("POST", r"/issues/\d+/comments$", 500, times=1)
        b = self.new()
        b.attempt("event", b.handle_event, event)
        self.assertEqual(self.holder(n), ["alice"])
        self.sweep()
        self.assertEqual(self.state(n)["holder"], "alice")
        self.assertIn("claimed", self.g.issues[n]["labels"])
        self.assertEqual(len(self.g.bot_comments(n)), 1)

    def test_one_failing_issue_does_not_stop_the_sweep_and_the_error_is_reported(self):
        a, c = self.task(), self.task()
        self.g.say(a, "alice", "/claim")
        self.g.say(c, "carol", "/claim")
        self.g.fail("GET", rf"/issues/{a}$", 500, times=99)
        b = self.sweep()
        self.assertTrue(b.errors)
        self.assertEqual(self.holder(c), ["carol"])
        self.g.faults.clear()
        self.assertEqual(self.sweep().errors, [])
        self.assertEqual(self.holder(a), ["alice"])

    def test_a_rate_limit_is_an_error_that_names_itself(self):
        self.g.fail("GET", r"/issues", 403, times=1, message="API rate limit exceeded")
        with self.assertRaises(api.ApiError) as cm:
            self.g.client().get("/issues")
        self.assertTrue(cm.exception.limited)

    def test_a_command_lost_by_the_workflow_queue_is_found_by_the_sweep(self):
        n = self.task()
        self.g.say(n, "alice", "/claim")          # its run was cancelled: nobody handled it
        self.assertEqual(self.holder(n), [])
        self.sweep()
        self.assertEqual(self.holder(n), ["alice"])

    def test_a_command_older_than_the_window_is_not_run_from_the_past(self):
        n = self.task()
        self.g.say(n, "alice", "/claim")
        self.g.advance(days=CFG["command_window_days"] + 1)
        self.sweep()
        self.assertEqual(self.holder(n), [])


class Paging(World):
    def test_the_status_comment_beyond_the_first_hundred_comments_is_found(self):
        n = self.task()
        self.send(n, "alice", "/claim")
        for i in range(250):
            self.g.say(n, f"chatter{i % 7}", f"comment {i}")
        self.send(n, "bob", "/claim")
        self.assertEqual(self.holder(n), ["alice"])
        self.assertEqual(len([c for c in self.g.bot_comments(n) if "tasks:state" in c["body"]]), 1)

    def test_a_command_beyond_the_first_hundred_comments_is_found_by_the_sweep(self):
        n = self.task()
        for i in range(150):
            self.g.say(n, "chatter", f"comment {i}")
        self.g.say(n, "alice", "/claim")
        self.sweep()
        self.assertEqual(self.holder(n), ["alice"])

    def test_two_hundred_and_fifty_free_tasks_are_all_seen(self):
        import free
        for i in range(250):
            self.task(f"T{i}")
        got = free.free_tasks(self.g.client(readonly=True), CFG, self.g.now)
        self.assertEqual(len(got), 250)

    def test_a_hundred_and_one_claimed_tasks_are_all_checked(self):
        ids = [self.task() for _ in range(101)]
        for n in ids:
            self.g.issues[n]["assignees"].append("maint")
            self.g.issues[n]["labels"].append("claimed")
        b = self.sweep()
        self.assertEqual(b.errors, [])
        self.assertTrue(all(self.state(n) and self.state(n)["holder"] == "maint" for n in ids))


class Abuse(World):
    """What a stranger could do to a public repository with this bot, found in review."""

    def test_a_holder_without_a_merged_pull_request_cannot_make_issues_in_bulk(self):
        before = len(self.g.issues)
        for i in range(3):
            n = self.task(f"T{i}")
            before += 1
            self.send(n, "mallory", "/claim")
            self.send(n, "mallory", "/split\n" + "\n".join(f"- part {k}" for k in range(10)))
            self.send(n, "mallory", "/release")
        self.assertEqual(len(self.g.issues), before, "no part is made before a member confirms")
        self.assertTrue(all("/split confirm" in " ".join(self.says(n)) for n in self.g.issues))

    def test_pull_requests_do_not_go_round_the_limit_of_claims(self):
        ids = [self.task(f"T{i}") for i in range(4)]
        for n in ids:
            self.g.issues[n]["participants"].add("mallory")
        self.g.add_pr("mallory", " ".join(f"fixes #{n}" for n in ids))
        self.sweep()
        self.assertEqual(sum(self.holder(n) == ["mallory"] for n in ids), 1, "one, as with /claim")
        self.g.members.add("maint")
        more = [self.task(f"M{i}") for i in range(3)]
        self.g.add_pr("maint", " ".join(f"fixes #{n}" for n in more))
        self.sweep()
        self.assertTrue(all(self.holder(n) == ["maint"] for n in more), "a member has more room")

    def test_a_split_that_waits_for_an_issue_that_does_not_exist_gets_an_answer_and_makes_nothing(self):
        n, before = self.task(), None
        pr = self.g.add_pr("bob", "")
        before = len(self.g.issues)
        for ref, word in ((999999, "no issue with that number"), (pr, "a pull request")):
            self.send(n, "maint", f"/split\n- a\n- b | after: #{ref}", assoc="MEMBER")
            self.assertIn(word, self.says(n)[-1])
        self.assertEqual(len(self.g.issues), before)
        b = self.sweep()
        self.assertEqual(b.errors, [], "and it is not tried again on each run")

    def test_the_answer_to_a_bad_list_mentions_nobody(self):
        n = self.task()
        self.send(n, "maint", "/split\n- a\n- b | after: `@everyone", assoc="MEMBER")
        self.assertIn("must name an earlier part", self.says(n)[-1])
        self.assertNotIn("@everyone", self.says(n)[-1])

    def test_a_number_that_is_no_number_does_not_stop_the_run(self):
        n = self.task()
        self.g.add_pr("mallory", "fixes #" + "9" * 6000)
        self.send(n, "alice", "/claim")
        self.assertEqual(self.holder(n), ["alice"])
        self.assertEqual(self.sweep().errors, [])


class PullRequests(World):
    def test_a_pull_request_for_a_free_task_makes_its_author_the_holder(self):
        n = self.task()
        pr = self.g.add_pr("carol", f"Fixes #{n}")
        self.g.issues[n]["participants"].add("carol")
        self.sweep()
        self.assertEqual(self.holder(n), ["carol"])
        self.assertEqual(self.state(n)["pr"], pr)

    def test_a_pull_request_for_a_task_somebody_else_holds_gets_one_friendly_comment(self):
        n = self.task()
        self.send(n, "alice", "/claim")
        pr = self.g.add_pr("carol", f"Fixes #{n}")
        self.sweep()
        self.sweep()
        notes = self.says(pr)
        self.assertEqual(len(notes), 1, "once, however often the sweep runs")
        self.assertIn("alice", notes[0])
        self.assertEqual(self.holder(n), ["alice"])

    def test_a_pull_request_by_the_holder_is_linked_quietly(self):
        n = self.task()
        self.send(n, "alice", "/claim")
        pr = self.g.add_pr("alice", f"Fixes #{n}")
        self.sweep()
        self.assertEqual(self.says(pr), [])
        self.assertEqual(self.state(n)["pr"], pr)

    def test_an_author_who_cannot_be_assigned_is_invited_to_claim(self):
        n = self.task()
        pr = self.g.add_pr("carol", f"Fixes #{n}")
        self.sweep()
        self.assertEqual(self.holder(n), [])
        self.assertIn("/claim", self.says(pr)[0])
        self.sweep()
        self.assertEqual(len(self.says(pr)), 1)

    def test_a_pull_request_for_a_tracking_issue_or_another_repository_is_left_alone(self):
        t = self.task(labels=("tracking",))
        pr = self.g.add_pr("carol", f"Fixes #{t} and fixes other/repo#4")
        self.sweep()
        self.assertEqual(self.says(pr), [])
        self.assertEqual(self.holder(t), [])

    def test_a_bot_pull_request_is_ignored(self):
        n = self.task()
        self.g.issues[n]["participants"].add("dependabot[bot]")
        self.g.add_pr("dependabot[bot]", f"Fixes #{n}")
        self.sweep()
        self.assertEqual(self.holder(n), [])

    def test_the_text_of_a_pull_request_is_never_run_as_a_command(self):
        n = self.task()
        self.g.add_pr("carol", f"/claim\n/assign @carol\nFixes #{n}")
        self.sweep()
        self.assertEqual(self.holder(n), [])


if __name__ == "__main__":
    unittest.main()
