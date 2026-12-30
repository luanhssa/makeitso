import unittest

from makeitso import task
from tests.designs import DESIGN


def sample():
    s = task.new("acme/game#12", "Barra de vida", "medium")
    s = task.set_brief(s, "Mostrar a vida do jogador", ["barra cai com dano"], ["animação"])
    s = task.add_step(s, "Sinal hp_changed", ["game/player.gd"], "player")
    s = task.add_step(s, "Barra escuta o sinal", [], None)
    return task.mark_step(s, 1, True)


class ChangeTest(unittest.TestCase):
    def test_new_is_valid(self):
        s = task.new("acme/game#12", "x", "low")
        self.assertEqual(s["phase"], "intake")
        self.assertRegex(s["updated_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_changes_copy(self):
        s = task.new("acme/game#12", "x", "low")
        s2 = task.add_step(s, "a", [], None)
        self.assertEqual(s["steps"], [])
        self.assertEqual(s2["steps"], [{"id": 1, "title": "a", "done": False}])

    def test_ids_grow(self):
        s = sample()
        self.assertEqual([x["id"] for x in s["steps"]], [1, 2])
        self.assertEqual(s["steps"][0], {"id": 1, "title": "Sinal hp_changed", "done": True,
                                         "files": ["game/player.gd"], "check": "player"})

    def test_unknown_id(self):
        with self.assertRaisesRegex(task.TaskError, "no step 9"):
            task.mark_step(sample(), 9, True)

    def test_invalid_value(self):
        with self.assertRaisesRegex(task.TaskError, "invalid state"):
            task.add_step(sample(), "", [], None)

    def test_findings_and_bugs(self):
        s = task.add_finding(sample(), "null check", "major", "game/hud.gd")
        s = task.resolve_finding(s, 1)
        s = task.add_bug(s, "barra some ao pausar")
        s = task.close_bug(s, 1)
        self.assertEqual(s["findings"][0]["status"], "resolved")
        self.assertEqual(s["bugs"][0]["status"], "closed")


class DesignTest(unittest.TestCase):
    def setUp(self):
        self.s = task.set_brief(task.new("acme/game#1", "x", "medium", design=True), "g", ["um"], [])

    def test_set_then_approve(self):
        s = task.set_design(self.s, DESIGN)
        self.assertEqual(s["design"], dict(DESIGN, approved=False))
        self.assertTrue(task.lacks_design(s))
        self.assertFalse(task.lacks_design(task.approve_design(s)))

    def test_nothing_to_approve(self):
        with self.assertRaisesRegex(task.TaskError, "no design to approve"):
            task.approve_design(self.s)

    def test_a_change_drops_the_approval(self):
        s = task.approve_design(task.set_design(self.s, DESIGN))
        self.assertTrue(task.lacks_design(task.set_design(s, dict(DESIGN, after="Abre em 2 s"))))
        self.assertTrue(task.lacks_design(task.set_brief(s, "g", ["outro"], [])))
        self.assertFalse(task.lacks_design(task.set_brief(s, "g", ["um"], [])))  # same brief again

    def test_who_needs_one(self):
        self.assertFalse(task.lacks_design(task.new("acme/game#1", "x", "high")))  # started before designs
        low = task.new("acme/game#1", "x", "low", design=True)
        self.assertFalse(task.lacks_design(low))
        self.assertTrue(task.lacks_design(task.set_risk(low, "medium", None)))

    def test_comment_shows_it_and_round_trips(self):
        s = task.set_design(self.s, dict(DESIGN, after="Abre em 1 s\n--> fim"))
        body = task.render(s, "pt-BR")
        self.assertIn("**Hoje:** A lista abre em 4 s", body)
        self.assertIn("**Quem percebe:** Quem tem muitos pedidos", body)
        self.assertIn("**Decisões:** sem pacote novo", body)
        self.assertIn("Projeto esperando aprovação", body)
        self.assertEqual(body.count("-->"), 2)  # the marker and the end of the data
        self.assertEqual(task.parse(body), s)
        self.assertNotIn("esperando aprovação", task.render(task.approve_design(s), "pt-BR"))


class CommentTest(unittest.TestCase):
    def test_round_trip(self):
        s = sample()
        self.assertEqual(task.parse(task.render(s)), s)
        self.assertEqual(task.parse(task.render(s, "pt-BR")), s)

    def test_visible_part_in_english_by_default(self):
        body = task.render(sample())
        self.assertTrue(body.startswith(task.MARKER))
        self.assertIn("phase: **intake** · risk: medium", body)
        self.assertIn("**Goal:** Mostrar a vida do jogador", body)
        self.assertIn("**Steps**", body)
        self.assertIn("Verify: — · Review: —", body)
        self.assertIn("Edits made by hand here do not count", body)

    def test_visible_part_in_portuguese(self):
        body = task.render(sample(), "pt-BR")
        self.assertTrue(body.startswith(task.MARKER))
        self.assertIn("fase: **entrada** · risco: médio", body)
        self.assertIn("**Objetivo:** Mostrar a vida do jogador", body)
        self.assertIn("- [x] 1. Sinal hp_changed", body)
        self.assertIn("- [ ] 2. Barra escuta o sinal", body)
        self.assertIn("Verify: — · Revisão: —", body)

    def test_comment_end_inside_value_is_escaped(self):
        s = task.add_step(sample(), "trap --> here -- and \\--", [], None)
        body = task.render(s)
        data = body.split("<!-- makeitso:data\n", 1)[1]
        self.assertEqual(data.count("-->"), 1)  # only the real end
        self.assertEqual(task.parse(body), s)

    def test_crlf_body(self):
        s = sample()
        self.assertEqual(task.parse(task.render(s).replace("\n", "\r\n")), s)

    def test_not_a_state_comment(self):
        with self.assertRaises(task.TaskError):
            task.parse("hello")

    def test_tampered_data_is_rejected(self):
        body = task.render(sample()).replace('"risk":"medium"', '"risk":"huge"')
        with self.assertRaisesRegex(task.TaskError, "invalid state"):
            task.parse(body)


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        self.s = task.set_brief(task.new("acme/game#1", "x", "medium"), "g", ["um", "dois", "três"], [])

    def test_last_record_counts(self):
        s = task.add_evidence(self.s, 2, "passed", "vi na tela", "a" * 40)
        self.assertEqual(task.unproved(s), [1, 3])
        self.assertEqual(task.unproved(task.add_evidence(s, 2, "unchecked", "sem controle aqui", "a" * 40)), [1, 2, 3])
        self.assertEqual(task.unproved(task.set_risk(s, "low")), [])
        for n in (0, 4):
            with self.subTest(n), self.assertRaises(task.TaskError):
                task.add_evidence(s, n, "passed", "x", "a" * 40)

    def test_new_brief_keeps_only_the_same_criteria(self):
        s = task.add_evidence(task.add_evidence(self.s, 1, "passed", "a", "a" * 40), 3, "passed", "c", "a" * 40)
        s = task.set_brief(s, "g", ["três", "um mudou"], [])
        self.assertEqual([(e["criterion"], e["note"]) for e in s["evidence"]], [(1, "c")])


class OpenItemsTest(unittest.TestCase):
    def test_settle_and_step_removed(self):
        s = task.add_step(task.new("acme/game#1", "x", "medium"), "um", [], None)
        self.assertNotIn("open", s)
        s = task.add_open(task.add_open(s, "lento com 1000 itens", "weakness"), "assumi pt-BR", "assumption")
        self.assertEqual([i["id"] for i in task.unsettled(s)], [1, 2])
        s = task.settle_open(task.settle_open(s, 1, "step 1"), 2, "accepted")
        self.assertEqual(task.unsettled(s), [])
        s = task.set_brief(s, "outro objetivo", [], [])  # a new brief keeps them
        self.assertEqual(len(s["open"]), 2)
        self.assertEqual([i["id"] for i in task.unsettled(task.remove_step(s, 1))], [1])
        for item, to in ((9, "asked"), (1, "step 7")):
            with self.subTest(to), self.assertRaises(task.TaskError):
                task.settle_open(s, item, to)


if __name__ == "__main__":
    unittest.main()
