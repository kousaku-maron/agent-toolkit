"""Tables for scripts/model.py: PR states, ticket states, and which link wins. Pure functions, no I/O."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import harvest  # noqa: E402
import model  # noqa: E402

CFG = harvest.parse_config({
    "repositories": {"o/r": {}}, "landed_bases": ["^main$"],
    "tracker": {"adapter": "/bin/true", "data_source_id": "db", "title_property": "Name", "status_property": "Status",
                "scope": {"assignee_property": "Assignee", "assignee_user_id": "a" * 32}},
}, "/bot")
T1, T2 = "1" * 32, "2" * 32


def item(n, is_pr=True, state="OPEN", draft=False, base="main", head=None, merged_at="", reason="",
         ticket_ids=(), closes=(), closers=()):
    return model.Item(key=f"o/r#{n}", repo="o/r", number=n, url=f"https://github.com/o/r/pull/{n}", title="",
                      is_pr=is_pr, state=state, state_reason=reason, draft=draft, base=base, head=head or f"f{n}",
                      head_sha="", merged_at=merged_at, closed_at=merged_at, author="", body_hash="",
                      ticket_ids=tuple(ticket_ids), closes=tuple(closes), open_closers=(), closers=tuple(closers),
                      in_scope=True)


def heads(*prs):
    out = {}
    for p in prs:
        out.setdefault((p.repo.lower(), p.head), []).append(p)
    return out


def tickets(*ids, urls=None):
    return {i: model.Ticket(id=i, url="", title="", status="", urls=tuple((urls or {}).get(i, ())), updated_at="",
                            listed=True) for i in ids}


class PrStateTest(unittest.TestCase):
    def test_table(self):
        parent_open = item(1, head="stack")
        parent_landed = item(2, state="MERGED", head="stack2", merged_at="2026-12-02")
        parent_early = item(3, state="MERGED", head="stack3", merged_at="2026-12-01")
        parents = heads(parent_open, parent_landed, parent_early)
        cases = [
            (item(10, draft=True), "draft"),
            (item(11), "open"),
            (item(12, state="CLOSED"), "closed"),
            (item(13, state="MERGED", merged_at="2026-12-01"), "landed"),
            (item(14, state="MERGED", base="stack", merged_at="2026-12-01"), "open"),
            (item(15, state="MERGED", base="stack2", merged_at="2026-12-01"), "landed"),
            (item(16, state="MERGED", base="stack3", merged_at="2026-12-05"), "unknown"),  # parent merged first
            (item(17, state="MERGED", base="nowhere", merged_at="2026-12-01"), "unknown"),
        ]
        for pr, want in cases:
            self.assertEqual(model.pr_state(CFG, pr, parents), want, pr.key)

    def test_a_cycle_is_unknown(self):
        a = item(1, state="MERGED", head="a", base="b", merged_at="2026-12-01")
        b = item(2, state="MERGED", head="b", base="a", merged_at="2026-12-01")
        self.assertEqual(model.pr_state(CFG, a, heads(a, b)), "unknown")


class TicketStateTest(unittest.TestCase):
    def test_table(self):
        o, d, c, l, u = item(1), item(2, draft=True), item(3, state="CLOSED"), item(4), item(5)
        states = {o.key: "open", d.key: "draft", c.key: "closed", l.key: "landed", u.key: "unknown"}
        issue_open = item(6, is_pr=False)
        issue_done = item(7, is_pr=False, state="CLOSED", reason="COMPLETED")
        issue_dropped = item(8, is_pr=False, state="CLOSED", reason="NOT_PLANNED")
        cases = [
            ([o, d, c, l], "open_pr"),
            ([d, c], "draft"),
            ([u, l], None),
            ([l, c, issue_open], "landed"),
            ([c, c], "all_closed"),
            ([issue_open], "no_pr"),
            ([issue_done], "landed"),
            ([issue_dropped], None),
        ]
        for items, want in cases:
            self.assertEqual(model.ticket_state(items, states), want, [i.key for i in items])


class LinkTest(unittest.TestCase):
    def test_routes_rank_item_body_then_ticket_then_find(self):
        it = item(1, ticket_ids=[T2])
        links, conflicts = model.resolve_links({it.key: it}, tickets(T1, T2, urls={T1: ["https://github.com/o/r/pull/1"]}),
                                               {}, {it.key: [T1]})
        self.assertEqual(links[it.key], model.Link(T2, "url", "item_body"))
        self.assertEqual(conflicts[it.key], [T1, T2])

    def test_owner_and_ai_decisions_win_over_urls(self):
        it = item(1, ticket_ids=[T1])
        for by in ("owner", "ai"):
            links, conflicts = model.resolve_links({it.key: it}, tickets(T1, T2), {"O/R#1": {"ticket": T2, "by": by}}, {})
            self.assertEqual(links[it.key], model.Link(T2, by))
            self.assertEqual(conflicts[it.key], [T1, T2])

    def test_none_keeps_an_item_unlinked_on_purpose(self):
        it = item(1)
        links, _ = model.resolve_links({it.key: it}, tickets(T1), {it.key: {"ticket": None, "by": "owner"}}, {})
        self.assertEqual(links[it.key].ticket, None)
        self.assertEqual(model.detect(CFG, {it.key: it}, {it.key: "open"}, tickets(T1), links, {}), [])

    def test_a_ticket_outside_the_data_source_never_links(self):
        it = item(1, ticket_ids=[T1])
        outside = {T1: model.Ticket(T1, "", "", "", (), "", False, in_data_source=False)}
        self.assertEqual(model.resolve_links({it.key: it}, outside, {}, {})[0], {})

    def test_closing_keywords_in_a_body(self):
        body = "Closes #3, fixes other/repo#4 and resolves https://github.com/o/r/issues/5. Mentions #6."
        self.assertEqual(model.closing_refs("o/r", body), ["o/r#3", "other/repo#4", "o/r#5"])


if __name__ == "__main__":
    unittest.main()
