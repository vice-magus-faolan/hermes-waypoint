"""Mission knowledge, not executable work ownership.

Selected-primitives derivative of t4lus-sec/pwn-board board_store.py at
7896f5e853ffca04dfd5f97a5b6a7a80eafee120 (MIT; see LICENSE/NOTICE.md).
Adapted bounded validation, per-operation connections and IMMEDIATE transaction
rollback pattern. No automatic evidence capture, native tasks or workflow.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager

APPLICATION_ID = 0x41434D31
SCHEMA_VERSION = 2
MAX_TEXT = 2000
MAX_DETAIL_IDS = 4
MAX_STEPS = 128
MAX_SECONDS = 3600
KINDS = {"evidence", "fact", "assumption", "intent", "hint", "challenge", "supersession"}
NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}\Z")
REF_RE = re.compile(r"r_[a-f0-9]{32}\Z")
REF_ERROR = ("refs must contain exact existing Waypoint record IDs from this mission. "
             "Put URLs and artifact paths in text.")
CHECKPOINT_START = "start"  # Bookmark before the first record, including in an empty mission.
CHECKPOINT_ERROR = ("since must be a checkpoint returned by changes or an exact record ID from this mission. "
                    "Use 'start' to list from the beginning.")
CHANGES_NOTICE = ("changes lists records in append order; links and challenges are not verdicts. "
                  "current_leads is a snapshot taken now, not something that changed. "
                  "Pauses, grants and reservations are not listed as changes. Use guide for other leads.")
MAX_CURRENT_LEADS = 5
MAX_UNLISTED_LINKS = 20
INSPECT_REASONS = {
    "intent": "Inspect this proposed investigation and its linked evidence before acting.",
    "challenge": "Inspect this challenge and its evidence; a reference is not a verdict.",
    "supersession": "Inspect what changed; citation-only and material changes are not classified.",
    "hint": "Inspect this operator hint in the context of the mission goal.",
    "evidence": "Inspect this observation and its scope before repeating a method.",
    "fact": "Inspect this recorded fact and its linked corrections, not a settled verdict.",
    "assumption": "Inspect this assumption and its linked corrections.",
}
TASK_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}/t_[a-f0-9]{8,32}\Z")
SCHEMA = """
CREATE TABLE missions (
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, origin TEXT NOT NULL,
 goal TEXT NOT NULL, acceptance TEXT NOT NULL, created REAL NOT NULL,
 deadline REAL NOT NULL, step_budget INTEGER NOT NULL, steps_used INTEGER NOT NULL,
 cancelled TEXT, paused TEXT);
CREATE TABLE grants (
 mission TEXT NOT NULL REFERENCES missions(id), seq INTEGER NOT NULL,
 actor TEXT NOT NULL, reason TEXT NOT NULL, created REAL NOT NULL,
 seconds INTEGER NOT NULL, added_steps INTEGER NOT NULL,
 deadline REAL NOT NULL, step_budget INTEGER NOT NULL,
 PRIMARY KEY(mission,seq));
CREATE TABLE records (
 mission TEXT NOT NULL REFERENCES missions(id), id TEXT NOT NULL,
 seq INTEGER NOT NULL, author TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
 refs TEXT NOT NULL, polarity TEXT NOT NULL, native_task TEXT, created REAL NOT NULL,
 PRIMARY KEY(mission,id), UNIQUE(mission,seq));
CREATE TABLE reservations (
 mission TEXT NOT NULL, intent TEXT NOT NULL, token TEXT NOT NULL UNIQUE,
 author TEXT NOT NULL, expires REAL NOT NULL, created REAL NOT NULL,
 ended REAL, outcome TEXT,
 FOREIGN KEY(mission,intent) REFERENCES records(mission,id));
CREATE UNIQUE INDEX active_reservation ON reservations(mission,intent) WHERE ended IS NULL;
CREATE INDEX reservation_history ON reservations(mission,created);
"""


class Refused(ValueError):
    """Invalid knowledge request or exhausted exploration, not a native denial."""


class InvitationTargetMissing(Refused):
    """The exact record identifying the invited mission is no longer present."""


def require(condition, message):
    if not condition:
        raise Refused(message)


def bounded(value, low, high, what):
    # Unlike upstream, do not coerce arbitrary objects into evidence text.
    require(isinstance(value, str), f"{what} must be text")
    require(low <= len(value) <= high, f"{what} must have {low}..{high} characters")
    require(all(c.isprintable() or c == "\n" for c in value), f"invalid {what}")
    return value


def valid_name(value):
    require(isinstance(value, str) and NAME_RE.fullmatch(value), "invalid name")
    return value


def integer(value, low, high, what):
    require(type(value) is int and low <= value <= high, f"invalid {what}")
    return value


def _path(value):
    path = Path(value).expanduser().resolve()
    require(path.name == "mission-knowledge.sqlite3", "use a dedicated mission-knowledge.sqlite3 file")
    return path


class Store:
    """An operator-bound domain store. Binding itself never creates files.

    Actor names are attribution, not authentication. Same-UID peers can alter
    this store; it is not an access-control boundary or an executable queue.
    """

    def __init__(self, path, *, invitation_anchor=None):
        self.path = _path(path)
        self.invitation_anchor = invitation_anchor

    @classmethod
    def initialize(cls, path):
        """Explicit operator setup, exclusively creating a NEW domain database.

        Never adopt/migrate an existing SQLite file or initialize native state.
        The parent directory must already exist and be operator-owned.
        """
        store = cls(path)
        fd = os.open(store.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        db = sqlite3.connect(store.path)
        try:
            db.executescript(f"PRAGMA application_id={APPLICATION_ID};\n"
                             f"PRAGMA user_version={SCHEMA_VERSION};\n{SCHEMA}")
            db.commit()
        finally:
            db.close()
        return store

    @contextmanager
    def _db(self, write=False, *, recover=True):
        # SQLite may need write access to roll back a hot journal on a read.
        # An availability check does not attempt recovery. Neither mode creates
        # a missing store, and both verify identity before the transaction.
        mode = "rw" if write or recover else "ro"
        db = sqlite3.connect(f"{self.path.as_uri()}?mode={mode}", uri=True, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            require(db.execute("PRAGMA application_id").fetchone()[0] == APPLICATION_ID,
                    "not a mission knowledge store")
            require(db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION,
                    "unsupported store version; use its matching source for recovery")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if self.invitation_anchor is not None:
                self._require_invitation_anchor(db)
            yield db
            db.commit()
        except BaseException:
            if db.in_transaction:
                db.rollback()
            raise
        finally:
            db.close()

    def _require_invitation_anchor(self, db):
        if db.execute("SELECT 1 FROM records WHERE mission=? AND id=?",
                      self.invitation_anchor).fetchone() is None:
            raise InvitationTargetMissing("invitation target missing or stale")

    @staticmethod
    def _mission(db, mission):
        valid_name(mission)
        row = db.execute("SELECT * FROM missions WHERE id=?", (mission,)).fetchone()
        require(row is not None, "unknown mission")
        return dict(row)

    @staticmethod
    def _mutation_denial(mission, now):
        if mission["cancelled"] is not None:
            return "mission cancelled"
        if mission["paused"] is not None:
            return "mission paused"
        if now >= mission["deadline"]:
            return "time budget exhausted"
        if mission["steps_used"] >= mission["step_budget"]:
            return "step budget exhausted"
        return None

    def _open(self, mission):
        reason = self._mutation_denial(mission, time.time())
        require(reason is None, reason)

    @staticmethod
    def _spend(db, mission):
        db.execute("UPDATE missions SET steps_used=steps_used+1 WHERE id=?", (mission,))

    def create(self, mission, *, actor, origin, goal, acceptance, steps=60, seconds=600):
        valid_name(mission)
        valid_name(actor)
        for label, value in (("origin", origin), ("goal", goal), ("acceptance", acceptance)):
            bounded(value, 1, MAX_TEXT, label)
        integer(steps, 1, MAX_STEPS, "steps")
        integer(seconds, 1, MAX_SECONDS, "seconds")
        with self._db(True) as db:
            require(db.execute("SELECT 1 FROM missions WHERE id=?", (mission,)).fetchone() is None,
                    "mission already exists")
            now = time.time()
            db.execute("INSERT INTO missions VALUES(?,?,?,?,?,?,?,?,?,NULL,NULL)",
                       (mission, actor, origin, goal, acceptance, now, now + seconds, steps, 0))
            self._grant(db, mission, actor, origin, now, seconds, steps, now + seconds, steps)
        return mission

    @staticmethod
    def _grant(db, mission, actor, reason, now, seconds, added_steps, deadline, budget):
        seq = db.execute("SELECT count(*) FROM grants WHERE mission=?", (mission,)).fetchone()[0]
        require(seq < MAX_STEPS, "mission grant history cap reached")
        db.execute("INSERT INTO grants VALUES(?,?,?,?,?,?,?,?,?)",
                   (mission, seq, actor, reason, now, seconds, added_steps, deadline, budget))

    def pause(self, mission, *, actor, reason):
        """Operator-only suspension. Ending leases prevents late filing after resume."""
        bounded(reason, 1, MAX_TEXT, "reason")
        with self._db(True) as db:
            current = self._mission(db, mission)
            require(actor == current["owner"], "only mission owner may pause")
            require(current["cancelled"] is None, "mission cancelled")
            require(current["paused"] is None, "already paused")
            db.execute("UPDATE missions SET paused=? WHERE id=?", (reason, mission))
            db.execute("UPDATE reservations SET ended=?,outcome='paused' WHERE mission=? AND ended IS NULL",
                       (time.time(), mission))

    def resume(self, mission, *, actor, reason, seconds, additional_steps=0):
        """Fresh finite owner grant; never reset expenditure or revive old tokens.

        The lifetime ceiling stays 128 mutations, including all grants. This is
        bounded exploration, not a model-token budget or a way around native caps.
        """
        bounded(reason, 1, MAX_TEXT, "reason")
        integer(seconds, 1, MAX_SECONDS, "seconds")
        integer(additional_steps, 0, MAX_STEPS, "additional steps")
        with self._db(True) as db:
            current = self._mission(db, mission)
            require(actor == current["owner"], "only mission owner may resume")
            require(current["cancelled"] is None, "mission cancelled")
            now = time.time()
            require(current["paused"] is not None or now >= current["deadline"]
                    or current["steps_used"] >= current["step_budget"], "mission is still active")
            budget = current["step_budget"] + additional_steps
            require(current["steps_used"] < budget <= MAX_STEPS,
                    "grant needs remaining steps within lifetime cap")
            # A new window invalidates every old reservation, even if its TTL
            # was extended by a backward wall-clock adjustment.
            db.execute("UPDATE reservations SET ended=?,outcome='expired' WHERE mission=? AND ended IS NULL",
                       (now, mission))
            db.execute("UPDATE missions SET paused=NULL,deadline=?,step_budget=? WHERE id=?",
                       (now + seconds, budget, mission))
            self._grant(db, mission, actor, reason, now, seconds, additional_steps, now + seconds, budget)

    @staticmethod
    def _record(db, mission, record_id, *, invalid_id="invalid record ID"):
        require(isinstance(record_id, str) and REF_RE.fullmatch(record_id), invalid_id)
        row = db.execute("SELECT * FROM records WHERE mission=? AND id=?",
                         (mission, record_id)).fetchone()
        require(row is not None, "unknown or cross-mission reference")
        result = dict(row)
        result["refs"] = json.loads(result["refs"])
        return result

    def _prepare(self, db, mission, actor, kind, text, refs, polarity, native_task):
        valid_name(actor)
        require(isinstance(kind, str) and kind in KINDS, "unknown kind")
        bounded(text, 1, MAX_TEXT, "text")
        require(isinstance(refs, (list, tuple)) and len(refs) <= 16, "invalid references")
        require(all(isinstance(ref, str) for ref in refs), REF_ERROR)
        require(len(set(refs)) == len(refs), "duplicate reference")
        previous = [self._record(db, mission["id"], ref, invalid_id=REF_ERROR) for ref in refs]
        require(isinstance(polarity, str) and polarity in {"positive", "negative", "unknown"},
                "invalid polarity")
        self._relationships(mission, actor, kind, previous, native_task)
        return {"mission": mission["id"], "id": "r_" + secrets.token_hex(16),
                "author": actor, "kind": kind, "text": text, "refs": list(refs),
                "polarity": polarity, "native_task": native_task, "created": time.time()}

    @staticmethod
    def _relationships(mission, actor, kind, previous, native_task):
        evidence = any(row["kind"] == "evidence" for row in previous)
        if kind == "fact":
            require(evidence, "fact requires recorded evidence, not proof of interpretation")
        if kind == "challenge":
            require(evidence and any(row["kind"] != "evidence" for row in previous),
                    "challenge requires target and evidence")
        if kind == "supersession":
            require(bool(previous), "supersession requires prior record")
        if kind == "hint":
            require(actor == mission["owner"], "only mission owner may leave operator hints")
        if kind == "intent":
            require(native_task is None or isinstance(native_task, str) and TASK_RE.fullmatch(native_task),
                    "invalid native task reference")
        else:
            require(native_task is None,
                    "native_task is only for intent records. Put evidence task pointers in text.")

    @staticmethod
    def _insert(db, record):
        seq = db.execute("SELECT count(*) FROM records WHERE mission=?", (record["mission"],)).fetchone()[0]
        db.execute("INSERT INTO records VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (record["mission"], record["id"], seq, record["author"], record["kind"],
                    record["text"], json.dumps(record["refs"]), record["polarity"],
                    record["native_task"], record["created"]))
        return record["id"]

    def append(self, mission, *, actor, kind, text, refs=(), polarity="unknown", native_task=None):
        with self._db(True) as db:
            current = self._mission(db, mission)
            self._open(current)
            record = self._prepare(db, current, actor, kind, text, refs, polarity, native_task)
            result = self._insert(db, record)
            self._spend(db, mission)
            return result

    def reserve(self, mission, intent, *, actor, ttl=60):
        """Atomic investigation reservation, NOT a native task/workspace claim."""
        valid_name(actor)
        integer(ttl, 1, 300, "lease ttl")
        with self._db(True) as db:
            current = self._mission(db, mission)
            self._open(current)
            require(self._record(db, mission, intent)["kind"] == "intent", "reserve an intent")
            now = time.time()
            held = db.execute("SELECT * FROM reservations WHERE mission=? AND intent=? AND ended IS NULL",
                              (mission, intent)).fetchone()
            if held is not None:
                require(held["expires"] <= now, "already reserved")
                db.execute("UPDATE reservations SET ended=?,outcome='expired' WHERE token=?",
                           (now, held["token"]))
            token = secrets.token_hex(16)
            expires = min(now + ttl, current["deadline"])
            db.execute("INSERT INTO reservations VALUES(?,?,?,?,?,?,NULL,NULL)",
                       (mission, intent, token, actor, expires, now))
            self._spend(db, mission)
            return {"token": token, "expires": expires, "intent": intent, "author": actor}

    def finish(self, mission, intent, *, actor, token, text, polarity="unknown", refs=()):
        """File sanitized evidence only while holding the current unexpired token."""
        with self._db(True) as db:
            current = self._mission(db, mission)
            self._open(current)
            held = db.execute("SELECT * FROM reservations WHERE mission=? AND intent=? AND ended IS NULL",
                              (mission, intent)).fetchone()
            require(held is not None and held["author"] == actor and held["token"] == token
                    and held["expires"] > time.time(), "stale or foreign reservation")
            require(isinstance(refs, (list, tuple)), "invalid references")
            record = self._prepare(db, current, actor, "evidence", text,
                                   [intent, *refs], polarity, None)
            result = self._insert(db, record)
            db.execute("UPDATE reservations SET ended=?,outcome='filed' WHERE token=?",
                       (time.time(), token))
            self._spend(db, mission)
            return result

    def cancel(self, mission, *, actor, reason):
        bounded(reason, 1, MAX_TEXT, "reason")
        with self._db(True) as db:
            current = self._mission(db, mission)
            require(actor == current["owner"], "only mission owner may cancel")
            require(current["cancelled"] is None, "already cancelled")
            # Cancellation does not spend exploration allowance, including at cap.
            db.execute("UPDATE missions SET cancelled=? WHERE id=?", (reason, mission))
            db.execute("UPDATE reservations SET ended=?,outcome='cancelled' WHERE mission=? AND ended IS NULL",
                       (time.time(), mission))

    def status(self, mission):
        with self._db() as db:
            current = self._mission(db, mission)
            current["records"] = db.execute("SELECT count(*) FROM records WHERE mission=?", (mission,)).fetchone()[0]
            current["reservations"] = db.execute("SELECT count(*) FROM reservations WHERE mission=?", (mission,)).fetchone()[0]
            current["time_expired"] = time.time() >= current["deadline"]
            current["grants"] = db.execute("SELECT count(*) FROM grants WHERE mission=?", (mission,)).fetchone()[0]
            return current

    def check(self, mission):
        """Read just the exact mission's eligibility, without attempting recovery."""
        valid_name(mission)
        try:
            self.path.stat()
            with self._db(recover=False) as db:
                row = db.execute(
                    "SELECT cancelled, paused, deadline, steps_used, step_budget FROM missions WHERE id=?",
                    (mission,),
                ).fetchone()
                if row is None:
                    return {"state": "mission missing"}
                reason = self._mutation_denial(row, time.time())
        except FileNotFoundError:
            return {"state": "store missing"}
        except InvitationTargetMissing:
            return {"state": "invitation target missing or stale"}
        except (sqlite3.Error, Refused, OSError, TypeError):
            return {"state": "store unavailable"}
        if reason is not None:
            return {"state": "readable", "writable": False, "reason": reason}
        return {"state": "readable", "writable": True}

    def guide(self, mission, *, offset=0, limit=20):
        """Suggest evidence to inspect, never an authorization or correction verdict."""
        integer(offset, 0, MAX_STEPS, "offset")
        integer(limit, 1, 20, "limit")
        with self._db() as db:
            current = self._mission(db, mission)
            rows = db.execute("SELECT id FROM records WHERE mission=? ORDER BY seq", (mission,))
            records = [self._record(db, mission, row['id']) for row in rows]
            now = time.time()
            self._add_correction_links(db, mission, records)
            self._add_intent_readiness(db, current, now, records)
            items = []
            for record in records:
                kind = record['kind']
                if kind not in {'intent', 'hint', 'challenge', 'supersession'} and not (
                    kind == 'evidence' and record['polarity'] == 'negative'
                ) and not (kind in {'fact', 'assumption', 'evidence'} and record['correction_links']['total']):
                    continue
                item = self._guide_item(record)
                items.append(item)
            # Categories are explicit, not a recency or numerical relevance score.
            order = {'intent': 0, 'challenge': 1, 'fact': 2, 'assumption': 2,
                     'evidence': 3, 'hint': 4, 'supersession': 5}
            items.sort(key=lambda item: order[item['kind']])
            selected = items[offset:offset + limit]
            following = offset + len(selected)
            return {'goal': current['goal'], 'reason': self._mutation_denial(current, now),
                    'items': selected, 'total': len(items), 'offset': offset,
                    'omitted': len(items) - len(selected),
                    'next_offset': following if following < len(items) else None,
                    'unlisted': self._unlisted(records, items),
                    'notice': 'Recorded links are not verdicts. Inspect correction scope and evidence; '
                              'negative evidence only rules out the method actually tested. '
                              'No item on any page lists or points to the unlisted records; read them with detail.'}

    @staticmethod
    def _unlisted(records, items):
        """Name records the whole guide leaves out, so few or no items cannot pass for an empty mission."""
        reachable = {item['id'] for item in items}
        for item in items:
            reachable.update(item['pointers'])
        left_out = [record for record in reversed(records) if record['id'] not in reachable]
        links = [{'id': record['id'], 'kind': record['kind']}
                 | ({'polarity': record['polarity']} if record['kind'] == 'evidence' else {})
                 for record in left_out[:MAX_UNLISTED_LINKS]]
        return {'links': links, 'total': len(left_out), 'omitted': len(left_out) - len(links)}

    def changes(self, mission, *, since=None, limit=20):
        """List records appended after a bookmark, apart from the current leads.

        Records are append-only, so an ID keeps its position while peers write.
        Nothing is stored about the reader: the caller keeps the checkpoint.
        """
        integer(limit, 1, 20, "limit")
        with self._db() as db:
            current = self._mission(db, mission)
            newest = db.execute("SELECT id, seq FROM records WHERE mission=? ORDER BY seq DESC LIMIT 1",
                                (mission,)).fetchone()
            newest_id, last = (newest["id"], newest["seq"]) if newest else (CHECKPOINT_START, -1)
            if since is None:
                since, after = newest_id, last
                notice = ("Checkpoint only: existing records are not listed as changes. Use guide or page to "
                          "read them, or since='start' to list them all. ")
            else:
                after = self._checkpoint_position(db, mission, since)
                notice = ""
            rows = db.execute("SELECT id FROM records WHERE mission=? AND seq>? ORDER BY seq LIMIT ?",
                              (mission, after, limit)).fetchall()
            records = [self._record(db, mission, row["id"]) for row in rows]
            self._add_correction_links(db, mission, records)
            reached = records[-1]["seq"] if records else after
            return {"checkpoint": records[-1]["id"] if records else since,
                    "changes": [self._change_item(db, mission, record, after) for record in records],
                    "remaining": last - reached, "recorded": last + 1,
                    "current_leads": self._current_leads(db, current, time.time()),
                    "notice": notice + CHANGES_NOTICE}

    @staticmethod
    def _checkpoint_position(db, mission, since):
        if since == CHECKPOINT_START:
            return -1
        require(isinstance(since, str) and REF_RE.fullmatch(since), CHECKPOINT_ERROR)
        row = db.execute("SELECT seq FROM records WHERE mission=? AND id=?", (mission, since)).fetchone()
        require(row is not None, CHECKPOINT_ERROR)
        return row["seq"]

    def _change_item(self, db, mission, record, after):
        item = self._preview(record)
        item["created"] = record["created"]
        targets = [self._record(db, mission, ref) for ref in record["refs"]]
        item["refs"] = [{"id": target["id"], "kind": target["kind"], "before_checkpoint": target["seq"] <= after}
                        for target in targets]
        item["correction_links"] = record["correction_links"]
        return item

    def _current_leads(self, db, mission, now):
        """Snapshot of recorded intents. Waypoint has no resolved state to filter on."""
        rows = db.execute("SELECT id FROM records WHERE mission=? AND kind='intent' ORDER BY seq", (mission["id"],))
        records = [self._record(db, mission["id"], row["id"]) for row in rows]
        self._add_correction_links(db, mission["id"], records)
        self._add_intent_readiness(db, mission, now, records)
        # Stable sort: leads with no filed attempt or linked evidence first, then oldest.
        records.sort(key=lambda record: bool(record["readiness"]["filed_attempts"]
                                             or record["readiness"]["evidence_links"]["total"]))
        shown = records[:MAX_CURRENT_LEADS]
        return {"as_of": now, "reason": self._mutation_denial(mission, now),
                "items": [self._guide_item(record) for record in shown],
                "total": len(records), "omitted": len(records) - len(shown)}

    @staticmethod
    def _preview(record):
        kind = record['kind']
        item = {'id': record['id'], 'kind': kind, 'author': record['author'],
                'text': record['text'][:160], 'text_omitted_chars': max(0, len(record['text']) - 160),
                'reason': INSPECT_REASONS[kind]}
        if kind == 'evidence':
            item['polarity'] = record['polarity']
            if record['polarity'] == 'negative':
                item['reason'] = 'Inspect this negative observation and the method actually tested before repeating it.'
        return item

    def _guide_item(self, record):
        kind = record['kind']
        pointers = list(record['refs'])
        links = record['correction_links']
        pointers.extend(link['id'] for link in links['links'])
        item = self._preview(record)
        item.update(pointers=list(dict.fromkeys(pointers)), corrections_omitted=links['omitted'])
        if kind == 'evidence' and record['polarity'] != 'negative':
            item['reason'] = 'Inspect this observation and linked corrections; links are not verdicts.'
        if kind == 'intent':
            readiness = record['readiness']
            item['readiness'] = readiness
            evidence_links = readiness['evidence_links']['links']
            item['pointers'] = list(dict.fromkeys(item['pointers'] + [
                link['id'] for link in evidence_links]))
            if readiness['state'] == 'held':
                item['reason'] = 'Coordinate with the holder and inspect linked evidence; do not duplicate held work.'
            elif readiness['state'] == 'unavailable':
                item['reason'] = 'Read the evidence; mission mutation is unavailable: ' + readiness['reason']
            else:
                polarities = {link['polarity'] for link in evidence_links}
                if 'positive' in polarities:
                    item['reason'] += ' Linked positive observations may support it; inspect their scope.'
                if 'negative' in polarities:
                    item['reason'] += ' Linked negative observations may rule out specific methods.'
                if not evidence_links:
                    item['reason'] += ' No linked evidence is visible.'
        if links['total']:
            item['reason'] += ' Linked corrections require inspection; their scope is not classified.'
        return item

    def page(self, mission, *, offset=0, limit=10, kind=None):
        integer(offset, 0, MAX_STEPS, "offset")
        integer(limit, 1, 20, "limit")
        require(kind is None or isinstance(kind, str) and kind in KINDS, "unknown kind")
        with self._db() as db:
            current = self._mission(db, mission)
            now = time.time()
            condition = "mission=?" + (" AND kind=?" if kind else "")
            args = (mission, kind) if kind else (mission,)
            total = db.execute(f"SELECT count(*) FROM records WHERE {condition}", args).fetchone()[0]
            rows = db.execute(f"SELECT id FROM records WHERE {condition} ORDER BY seq LIMIT ? OFFSET ?",
                              (*args, limit, offset)).fetchall()
            records = [self._record(db, mission, row["id"]) for row in rows]
            for record in records:
                record["text_omitted_chars"] = max(0, len(record["text"]) - 160)
                record["text"] = record["text"][:160]
            self._add_correction_links(db, mission, records)
            self._add_intent_readiness(db, current, now, records)
            following = offset + len(records)
            return {"total": total, "offset": offset, "returned": len(records),
                    "omitted": total - len(records),
                    "next_offset": following if following < total else None, "records": records}

    @staticmethod
    def _add_correction_links(db, mission, records):
        """Decorate read results with direct incoming refs, not correction verdicts."""
        if not records:
            return
        by_id = {}
        for record in records:
            by_id[record["id"]] = record["correction_links"] = {"links": [], "total": 0, "omitted": 0}
        # Appends can reference only existing records in the same mission. Scan its
        # lifetime-bounded correction rows once for the selected records.
        corrections = db.execute(
            "SELECT id, kind, refs FROM records "
            "WHERE mission=? AND kind IN ('challenge', 'supersession') ORDER BY seq DESC", (mission,))
        for correction in corrections:
            for ref in json.loads(correction["refs"]):
                summary = by_id.get(ref)
                if summary is None:
                    continue
                summary["total"] += 1
                if len(summary["links"]) < 4:
                    summary["links"].append({"id": correction["id"], "kind": correction["kind"]})
                else:
                    summary["omitted"] += 1

    def _add_intent_readiness(self, db, mission, now, records):
        reason = self._mutation_denial(mission, now)
        by_id = {}
        for record in records:
            if record["kind"] != "intent":
                continue
            readiness = {"state": "available", "filed_attempts": 0,
                         "evidence_links": {"links": [], "total": 0, "omitted": 0}}
            if reason is not None:
                readiness.update(state="unavailable", reason=reason)
            by_id[record["id"]] = record["readiness"] = readiness
        if not by_id:
            return

        # Scan the mission's bounded history once for the selected intents.
        reservations = db.execute(
            "SELECT intent, author, expires, ended, outcome FROM reservations WHERE mission=?",
            (mission["id"],))
        for row in reservations:
            readiness = by_id.get(row["intent"])
            if readiness is None:
                continue
            if row["ended"] is not None and row["outcome"] == "filed":
                readiness["filed_attempts"] += 1
            elif reason is None and row["ended"] is None and row["expires"] > now:
                readiness.update(state="held", author=row["author"], expires=row["expires"])
        self._add_intent_evidence_links(db, mission["id"], by_id)

    @staticmethod
    def _add_intent_evidence_links(db, mission, by_id):
        # A reference links evidence to an intent, not to a specific lease.
        evidence = db.execute(
            "SELECT id, polarity, refs FROM records WHERE mission=? AND kind='evidence' "
            "ORDER BY (polarity = 'negative') DESC, seq DESC", (mission,))
        for row in evidence:
            for ref in json.loads(row["refs"]):
                readiness = by_id.get(ref)
                if readiness is None:
                    continue
                summary = readiness["evidence_links"]
                summary["total"] += 1
                if len(summary["links"]) < 4:
                    summary["links"].append({"id": row["id"], "polarity": row["polarity"]})
                else:
                    summary["omitted"] += 1

    def detail(self, mission, record_id):
        return self._details(mission, [record_id])[0]

    def detail_many(self, mission, record_ids):
        require(isinstance(record_ids, list) and 1 <= len(record_ids) <= MAX_DETAIL_IDS,
                f"record_ids must be an array of 1 to {MAX_DETAIL_IDS} exact record IDs")
        require(all(isinstance(record_id, str) for record_id in record_ids), "invalid record ID")
        require(len(set(record_ids)) == len(record_ids), "duplicate record ID")
        return {"records": self._details(mission, record_ids)}

    def _details(self, mission, record_ids):
        with self._db() as db:
            current = self._mission(db, mission)
            now = time.time()
            records = [self._record(db, mission, record_id) for record_id in record_ids]
            self._add_correction_links(db, mission, records)
            self._add_intent_readiness(db, current, now, records)
            return records

    def export_markdown(self, mission):
        with self._db() as db:
            current = self._mission(db, mission)
            now = time.time()
            reason = self._mutation_denial(current, now)
            rows = db.execute("SELECT * FROM records WHERE mission=? ORDER BY seq", (mission,)).fetchall()
            reservations = db.execute(
                "SELECT intent, author, expires, ended, outcome FROM reservations "
                "WHERE mission=? ORDER BY created,token", (mission,)).fetchall()
            grants = db.execute("SELECT * FROM grants WHERE mission=? ORDER BY seq", (mission,)).fetchall()
            lines = [f"# Mission {mission}", f"Owner: {current['owner']}",
                     f"Origin: {current['origin']}", f"Goal: {current['goal']}",
                     f"Acceptance: {current['acceptance']}",
                     f"Steps: {current['steps_used']}/{current['step_budget']}; deadline: {current['deadline']}",
                     f"Cancellation: {current['cancelled']}",
                     f"Suspension: {current['paused']}",
                     "Recorded evidence is not verified interpretation. Native task links grant no authority."]
            for row in rows:
                lines.extend([f"\n## {row['id']} — {row['kind']} ({row['polarity']})",
                              f"Author: {row['author']}; native task: {row['native_task']}",
                              f"References: {row['refs']}", row['text']])
            lines.append("\n## Reservation history (not native claims)")
            for row in reservations:
                outcome = row["outcome"]
                if row["ended"] is None:
                    if row["expires"] <= now:
                        outcome = "elapsed"
                    else:
                        outcome = "inactive" if reason is not None else "held"
                lines.append(f"{row['intent']} / {row['author']} / expires {row['expires']} / {outcome}")
            lines.append("\n## Operator grant history")
            for row in grants:
                lines.append(f"{row['seq']} / {row['actor']} / at {row['created']} / {row['reason']} / "
                             f"seconds {row['seconds']} / added steps {row['added_steps']} / "
                             f"budget {row['step_budget']} / deadline {row['deadline']}")
            return "\n".join(lines) + "\n"

    def backup(self, destination):
        """Operator-only consistent whole-store backup; never overwrite a target."""
        destination = Path(destination).resolve()
        fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with self._db() as source:
            target = sqlite3.connect(destination)
            try:
                source.backup(target)
            finally:
                target.close()
