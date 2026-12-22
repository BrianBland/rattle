# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""A fake GitHub for the tests of the task bot: the transport that api.Client talks to.

It keeps issues, pull requests, comments, reactions, sub-issues and blockers in memory and answers
the same URLs the real API does, with real paging (`per_page`, `page`) and GitHub's habits that the
bot has to live with: assigning a login that cannot be assigned is dropped without an error, a
blocker's `state_reason` says why it closed, and ids differ from numbers. Faults can be planted
for any request. Nothing here is imported by the bot.
"""
import json
import re
import urllib.parse
from datetime import datetime, timedelta, timezone

import api

BOT = {"login": "github-actions[bot]", "type": "Bot"}


class Fake:
    def __init__(self, repo="o/r", now=None):
        self.repo = repo
        self.now = now or datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)
        self.issues, self.comments, self.prs = {}, {}, {}
        self.members, self.next_number, self.next_id = set(), 1, 1000
        self.faults, self.log, self.merged = [], [], {}
        self.drop_reactions = False

    # ---------------------------------------------------------------- building the world

    def stamp(self):
        return self.now.strftime("%Y-%m-%dT%H:%M:%SZ")

    def advance(self, **kw):
        self.now += timedelta(**kw)

    def _id(self):
        self.next_id += 1
        return self.next_id

    def add_issue(self, title="A task", body="", labels=(), user="maint", milestone=None, number=None, state="open"):
        n = number or self.next_number
        self.next_number = max(self.next_number, n) + 1
        self.issues[n] = {"id": self._id(), "number": n, "title": title, "body": body, "state": state, "state_reason": None,
                          "labels": list(labels), "assignees": [], "milestone": milestone, "user": user, "sub": [], "blocked": [],
                          "created_at": self.stamp(), "updated_at": self.stamp(), "participants": {user}}
        return n

    def add_pr(self, author, body="", title="A change", files=(), draft=False, merged=False):
        n = self.next_number
        self.next_number += 1
        self.prs[n] = {"id": self._id(), "number": n, "title": title, "body": body, "user": author, "files": list(files), "draft": draft,
                       "state": "closed" if merged else "open", "updated_at": self.stamp(), "created_at": self.stamp()}
        self.issues[n] = {"id": self.prs[n]["id"], "number": n, "title": title, "body": body, "state": self.prs[n]["state"], "state_reason": None,
                          "labels": [], "assignees": [], "milestone": None, "user": author, "sub": [], "blocked": [], "pr": True,
                          "created_at": self.stamp(), "updated_at": self.stamp(), "participants": {author}}
        if merged:
            self.merged[author] = self.merged.get(author, 0) + 1
        return n

    def touch_pr(self, n):
        self.prs[n]["updated_at"] = self.stamp()

    def say(self, issue, login, body, assoc="NONE", kind="User"):
        """A person writes a comment. Returns the event GitHub would send for it."""
        cid = self._id()
        c = {"id": cid, "issue": issue, "user": {"login": login, "type": kind}, "body": body, "created_at": self.stamp(),
             "updated_at": self.stamp(), "author_association": assoc, "reactions": []}
        self.comments[cid] = c
        self.issues[issue]["participants"].add(login)
        return {"action": "created", "issue": self.view_issue(self.issues[issue]), "comment": self.view_comment(c)}

    def from_bot(self, issue, body):
        cid = self._id()
        self.comments[cid] = {"id": cid, "issue": issue, "user": dict(BOT), "body": body, "created_at": self.stamp(), "updated_at": self.stamp(),
                              "author_association": "NONE", "reactions": []}
        return cid

    def bot_comments(self, issue):
        return [c for c in self.comments.values() if c["issue"] == issue and c["user"]["login"] == BOT["login"]]

    def assignable(self, issue, login):
        return login in self.members or login in self.issues[issue]["participants"]

    def fail(self, method, pattern, status=500, times=1, skip=0, message="boom"):
        self.faults.append({"method": method, "re": re.compile(pattern), "status": status, "times": times, "skip": skip, "message": message})

    # ---------------------------------------------------------------- views

    def user(self, login):
        return {"login": login, "type": "Bot" if login.endswith("[bot]") else "User"}

    def view_issue(self, i):
        out = {"id": i["id"], "number": i["number"], "title": i["title"], "body": i["body"], "state": i["state"], "state_reason": i["state_reason"],
               "labels": [{"name": n} for n in i["labels"]], "assignees": [self.user(a) for a in i["assignees"]],
               "milestone": ({"title": i["milestone"], "number": 1} if i["milestone"] else None), "user": self.user(i["user"]),
               "html_url": f"https://github.com/{self.repo}/issues/{i['number']}", "created_at": i["created_at"], "updated_at": i["updated_at"],
               "issue_dependencies_summary": {"blocked_by": sum(1 for b in i["blocked"] if self.issues[b]["state"] == "open"), "blocking": 0,
                                              "total_blocked_by": len(i["blocked"]), "total_blocking": 0},
               "sub_issues_summary": {"total": len(i["sub"]), "completed": 0, "percent_completed": 0}}
        if i.get("pr"):
            out["pull_request"] = {}
        return out

    def view_comment(self, c):
        return {"id": c["id"], "user": c["user"], "body": c["body"], "created_at": c["created_at"], "updated_at": c["updated_at"],
                "author_association": c["author_association"], "issue_url": f"https://api.github.com/repos/{self.repo}/issues/{c['issue']}"}

    def view_pr(self, p):
        return {"number": p["number"], "title": p["title"], "body": p["body"], "state": p["state"], "draft": p["draft"],
                "user": self.user(p["user"]), "updated_at": p["updated_at"], "created_at": p["created_at"],
                "author_association": "MEMBER" if p["user"] in self.members else "NONE"}

    # ---------------------------------------------------------------- the transport

    def __call__(self, method, url, headers, data):
        u = urllib.parse.urlparse(url)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        path = u.path
        self.log.append((method, path + ("?" + u.query if u.query else "")))
        for f in self.faults:
            if f["method"] == method and f["re"].search(path):
                if f["skip"] > 0:
                    f["skip"] -= 1
                    continue
                if f["times"] > 0:
                    f["times"] -= 1
                    return f["status"], {}, json.dumps({"message": f["message"]}).encode()
        body = json.loads(data.decode()) if data else None
        prefix = f"/repos/{self.repo}"
        rel = path[len(prefix):] if path.startswith(prefix) else path
        try:
            status, out = self.route(method, rel, q, body)
        except KeyError:
            status, out = 404, {"message": "Not Found"}
        return status, {}, (json.dumps(out).encode() if out is not None else b"")

    def page(self, items, q):
        per, page = int(q.get("per_page", 30)), int(q.get("page", 1))
        return items[(page - 1) * per: page * per]

    def route(self, m, p, q, b):
        if m == "GET" and p == "/search/issues":
            who = re.search(r"author:(\S+)", q["q"]).group(1)
            return 200, {"total_count": self.merged.get(who, 0), "items": []}
        if m == "GET" and p == "/issues":
            items = list(self.issues.values())
            if q.get("state", "open") != "all":
                items = [i for i in items if i["state"] == q.get("state", "open")]
            if "labels" in q:
                items = [i for i in items if all(x in i["labels"] for x in q["labels"].split(","))]
            if "assignee" in q:
                items = [i for i in items if (i["assignees"] if q["assignee"] == "*" else q["assignee"] in i["assignees"])]
            items.sort(key=lambda i: i["number"], reverse=q.get("direction") == "desc")
            return 200, [self.view_issue(i) for i in self.page(items, q)]
        if m == "POST" and p == "/issues":
            n = self.add_issue(b["title"], b.get("body", ""), b.get("labels", ()), user=BOT["login"])
            return 201, self.view_issue(self.issues[n])
        if m == "GET" and p == "/issues/comments":
            items = sorted(self.comments.values(), key=lambda c: c["id"])
            if "since" in q:
                items = [c for c in items if c["updated_at"] >= q["since"]]
            return 200, [self.view_comment(c) for c in self.page(items, q)]
        r = re.fullmatch(r"/issues/comments/(\d+)(/reactions)?", p)
        if r:
            c = self.comments[int(r.group(1))]
            if r.group(2) is None:
                if m == "PATCH":
                    c["body"], c["updated_at"] = b["body"], self.stamp()
                return 200, self.view_comment(c)
            if m == "GET":
                return 200, [{"content": x[1], "user": self.user(x[0])} for x in self.page(c["reactions"], q)]
            if not self.drop_reactions:
                c["reactions"].append((BOT["login"], b["content"]))
            return 201, {"content": b["content"]}
        r = re.fullmatch(r"/issues/(\d+)(?:/(.*))?", p)
        if r:
            n, rest = int(r.group(1)), r.group(2)
            i = self.issues[n]
            if rest is None:
                if m == "PATCH":
                    i.update(b, updated_at=self.stamp())
                return 200, self.view_issue(i)
            if rest == "comments":
                if m == "GET":
                    items = sorted([c for c in self.comments.values() if c["issue"] == n], key=lambda c: c["id"])
                    return 200, [self.view_comment(c) for c in self.page(items, q)]
                cid = self.from_bot(n, b["body"])
                return 201, self.view_comment(self.comments[cid])
            if rest == "assignees":
                if m == "POST":
                    for a in b["assignees"]:
                        if self.assignable(n, a) and a not in i["assignees"]:
                            i["assignees"].append(a)
                else:
                    i["assignees"] = [a for a in i["assignees"] if a not in b["assignees"]]
                return 201 if m == "POST" else 200, self.view_issue(i)
            if rest == "labels":
                for x in b["labels"]:
                    if x not in i["labels"]:
                        i["labels"].append(x)
                return 200, [{"name": x} for x in i["labels"]]
            if rest.startswith("labels/"):
                name = urllib.parse.unquote(rest[7:])
                if name not in i["labels"]:
                    return 404, {"message": "Label does not exist"}
                i["labels"].remove(name)
                return 200, []
            if rest == "sub_issues":
                if m == "GET":
                    return 200, [self.view_issue(self.issues[s]) for s in self.page(i["sub"], q)]
                child = next(x for x in self.issues.values() if x["id"] == b["sub_issue_id"])
                if len(i["sub"]) >= 100:
                    return 422, {"message": "too many sub-issues"}
                i["sub"].append(child["number"])
                return 201, self.view_issue(child)
            if rest == "dependencies/blocked_by":
                if m == "GET":
                    return 200, [self.view_issue(self.issues[s]) for s in self.page(i["blocked"], q)]
                other = next(x for x in self.issues.values() if x["id"] == b["issue_id"])
                if other["number"] in i["blocked"]:
                    return 422, {"message": "already blocked"}
                i["blocked"].append(other["number"])
                return 201, self.view_issue(other)
        if m == "GET" and p == "/pulls":
            items = [x for x in self.prs.values() if x["state"] == q.get("state", "open")]
            return 200, [self.view_pr(x) for x in self.page(items, q)]
        r = re.fullmatch(r"/pulls/(\d+)/files", p)
        if r:
            return 200, [{"filename": f} for f in self.page(self.prs[int(r.group(1))]["files"], q)]
        return 404, {"message": f"no route {m} {p}"}

    def client(self, **kw):
        return api.Client(self.repo, token="t", transport=self, **kw)


def pretty_log(fake, only=("POST", "PATCH", "DELETE")):
    return [f"{m} {p}" for m, p in fake.log if m in only]
