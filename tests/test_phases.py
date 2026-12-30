import unittest

from makeitso import phases, ship, task
from tests.designs import approved

TREE = "a" * 40
OTHER = "b" * 40


def state(risk="medium"):
    return task.new("acme/game#12", "Barra de vida", risk)


def planned():
    s = task.set_brief(state(), "Mostrar a vida", [], [])
    s = task.add_step(s, "um", [], None)
    return task.add_step(s, "dois", [], None)


def all_done():
    return task.mark_step(task.mark_step(planned(), 1, True), 2, True)


class MissingTest(unittest.TestCase):
    def test_early_phases(self):
        s = state()
        self.assertEqual(phases.missing(s, "brief", TREE), [])
        self.assertEqual(phases.missing(s, "plan", TREE), [("brief", [])])
        self.assertEqual(phases.missing(s, "implement", TREE), [("plan", [])])

    def test_low_risk_needs_no_brief_or_plan(self):
        s = state("low")
        self.assertEqual(phases.missing(s, "plan", TREE), [])
        self.assertEqual(phases.missing(s, "implement", TREE), [])
        self.assertEqual(phases.reached(s, TREE), "verify")  # no steps, none open

    def test_verify_needs_steps_done(self):
        s = task.mark_step(planned(), 1, True)
        self.assertEqual(phases.missing(s, "verify", TREE), [("steps", [2])])

    def test_review_needs_green_verify_on_this_tree(self):
        s = all_done()
        self.assertEqual(phases.missing(s, "review", TREE), [("verify", [])])
        s = phases.record_verify(s, TREE, True)
        self.assertEqual(phases.missing(s, "review", TREE), [])
        self.assertEqual(phases.missing(s, "review", OTHER), [("verify", [])])
        self.assertEqual(phases.missing(s, "review", None), [("verify", [])])

    def test_ship_needs_approval_and_no_open_findings(self):
        s = phases.record_verify(all_done(), TREE, True)
        s = phases.record_review(s, TREE, "approved")
        s = task.add_finding(s, "x", "minor", None)
        self.assertEqual(phases.missing(s, "ship", TREE), [("findings", [1])])
        s = task.resolve_finding(s, 1)
        self.assertEqual(phases.missing(s, "ship", TREE), [])
        self.assertEqual(phases.reached(s, TREE), "ship")
        self.assertEqual(phases.missing(s, "ship", OTHER), [("review", [])])


class DesignGateTest(unittest.TestCase):
    def test_plan_waits_for_the_approval(self):
        s = task.set_brief(task.new("acme/game#12", "x", "medium", design=True), "g", [], [])
        self.assertEqual(phases.missing(s, "plan", TREE), [("design", [])])
        self.assertEqual(phases.follow(s, TREE)["phase"], "brief")
        self.assertIn("design approved by the user", phases.next_info(s, TREE)["missing"])
        self.assertIn("falta o projeto aprovado", "\n".join(phases.summary(s, TREE, "pt-BR")))

    def test_skip_waives_it(self):
        s, gaps = phases.enter(task.new("acme/game#12", "x", "medium", design=True), "implement", TREE)
        self.assertIn(("design", []), gaps)
        self.assertNotIn("design approved by the user", phases.next_info(s, TREE).get("missing", []))


class UnapprovedDesignTest(unittest.TestCase):
    def test_warns_when_the_approval_was_taken_back(self):
        s = approved(task.set_brief(task.new("acme/game#12", "x", "medium", design=True), "g", ["a"], []))
        s, _ = phases.enter(s, "review", TREE)
        self.assertNotIn("design", " ".join(phases.warnings(s, TREE)))
        s = task.set_brief(s, "g", ["b"], [])
        self.assertIn("the design has no approval", " ".join(phases.warnings(s, TREE)))
        self.assertNotIn("the design has no approval", " ".join(phases.warnings(state(), TREE)))


class ReachedTest(unittest.TestCase):
    def test_stops_at_first_gap(self):
        s = phases.record_verify(planned(), TREE, True)  # green verify, but steps open
        self.assertEqual(phases.reached(s, TREE), "implement")

    def test_skip_waives_planning_only(self):
        s, gaps = phases.enter(state(), "review", TREE)  # adopted mid-way, no brief or plan
        self.assertEqual(gaps, [("brief", []), ("plan", []), ("verify", [])])
        self.assertEqual(phases.reached(s, TREE), "verify")
        s = phases.record_verify(s, TREE, True)
        s = phases.record_review(s, TREE, "approved")
        self.assertEqual(phases.reached(s, TREE), "ship")
        s = task.add_finding(s, "x", "minor", None)  # code conditions still count
        self.assertEqual(phases.reached(s, TREE), "review")
        self.assertEqual(phases.reached(state(), TREE), "brief")  # no skip, no waiver

    def test_next_info(self):
        info = phases.next_info(task.mark_step(planned(), 1, True), TREE)
        self.assertEqual(info, {"ref": "acme/game#12", "phase": "intake", "reached": "implement",
                                "next": "verify", "missing": ["steps open: 2"], "warnings": []})


class EnterTest(unittest.TestCase):
    def test_forward_with_conditions_is_silent(self):
        s, gaps = phases.enter(planned(), "implement", TREE)
        self.assertEqual((s["phase"], gaps, s["skips"]), ("implement", [], []))

    def test_forward_without_conditions_records_skip(self):
        s, gaps = phases.enter(state(), "review", TREE)
        self.assertEqual(s["phase"], "review")
        self.assertEqual(gaps, [("brief", []), ("plan", []), ("verify", [])])
        self.assertEqual(s["skips"][0]["from"], "intake")
        self.assertEqual(s["skips"][0]["missing"],
                         ["brief", "plan with at least one step", "verify green on the current code"])

    def test_phases_jumped_over_count(self):
        # No open steps, so verify itself lacks nothing; plan and implement do.
        s, gaps = phases.enter(state(), "verify", TREE)
        self.assertEqual(gaps, [("brief", []), ("plan", [])])
        self.assertEqual((s["skips"][0]["from"], s["skips"][0]["to"]), ("intake", "verify"))
        self.assertEqual((s["phase"], phases.reached(s, TREE)), ("verify", "verify"))
        s, gaps = phases.enter(state("low"), "verify", TREE)
        self.assertEqual((gaps, s["skips"]), ([], []))

    def test_going_back_is_free(self):
        s, _ = phases.enter(state(), "review", TREE)
        s, gaps = phases.enter(s, "plan", TREE)
        self.assertEqual((s["phase"], gaps, len(s["skips"])), ("plan", [], 1))


class FollowTest(unittest.TestCase):
    def phase(self, s, tree=TREE):
        return phases.follow(s, tree)["phase"]

    def test_follows_the_work(self):
        self.assertEqual(self.phase(state()), "intake")
        self.assertEqual(self.phase(planned()), "plan")
        self.assertEqual(self.phase(task.mark_step(planned(), 1, True)), "implement")
        self.assertEqual(self.phase(all_done()), "verify")
        green = phases.record_verify(all_done(), TREE, True)
        self.assertEqual(self.phase(green), "review")
        self.assertEqual(self.phase(green, OTHER), "verify")  # code changed after verify
        self.assertEqual(self.phase(phases.record_review(green, TREE, "approved")), "ship")

    def test_stops_at_a_missing_condition(self):
        s = task.add_step(state(), "um", [], None)  # medium risk, no brief: plan waits for it
        self.assertEqual(self.phase(s), "brief")

    def test_never_goes_back(self):
        s, _ = phases.enter(planned(), "review", TREE)
        self.assertEqual(self.phase(s), "review")

    def test_no_change_returns_same_state(self):
        s = state()
        self.assertIs(phases.follow(s, TREE), s)


class CountersTest(unittest.TestCase):
    def test_verify_fails_in_row(self):
        s = phases.record_verify(all_done(), TREE, False)
        s = phases.record_verify(s, TREE, False)
        self.assertEqual(s["verify"]["fails_in_row"], 2)
        self.assertIn("verify failed 2 times", phases.warnings(s, TREE)[0])
        s = phases.record_verify(s, TREE, True)
        self.assertEqual(s["verify"]["fails_in_row"], 0)
        self.assertEqual(phases.warnings(s, TREE), [])

    def test_review_cycles(self):
        s = phases.record_review(all_done(), TREE, "changes")
        s = phases.record_review(s, TREE, "changes")
        self.assertEqual(s["review"]["cycles"], 2)
        self.assertIn("review asked for changes 2 times", phases.warnings(s, TREE)[0])
        s = phases.record_review(s, TREE, "approved")
        self.assertEqual((s["review"]["cycles"], phases.warnings(s, TREE)), (2, []))

    def test_no_git_warns(self):
        self.assertIn("not a git repository", phases.warnings(state(), None)[0])


class SecondLookTest(unittest.TestCase):
    def test_warns_until_the_reviewer_took_part(self):
        medium = state()
        look = task.set_risk(medium, "medium", "de onde sai o tiro")
        for s, warns in ((medium, False), (look, True), (state("high"), True), (state("low"), False)):
            with self.subTest(s["task"]):
                self.assertEqual(phases.no_reviewer(s), [])  # no review yet: nothing to say
                self.assertEqual(bool(phases.no_reviewer(phases.record_review(s, TREE, "approved"))), warns)
        self.assertIn("(de onde sai o tiro)", phases.warnings(phases.record_review(look, TREE, "approved"), TREE)[0])
        s = phases.record_review(look, OTHER, "changes", independent=True)
        self.assertEqual(phases.no_reviewer(phases.record_review(s, TREE, "approved")), [])  # the fixes need no new one
        self.assertNotIn("second_look", task.set_risk(look, "low")["task"])


class AttemptsTest(unittest.TestCase):
    def tries(self, *results, s=None, method="retoque"):
        s = s or state()
        for r in results:
            s = task.add_attempt(s, "espada", method, r)
        return s

    def test_limits(self):
        for results, why in ((("refused", "refused"), "refused 2 times"), (("same",) * 3, "no better after 3 tries"),
                             (("refused", "better", "refused"), "refused 2 times")):
            with self.subTest(results):
                self.assertIn(f"espada: {why} with the same method (retoque)",
                              phases.warnings(self.tries(*results), TREE)[0])
        for results in (("refused",), ("same", "same"), ("same", "same", "better", "same"),
                        ("refused", "refused", "accepted")):
            with self.subTest(results):
                self.assertEqual(phases.warnings(self.tries(*results), TREE), [])

    def test_another_method_starts_again_and_the_total_stays(self):
        s = self.tries("refused", s=self.tries("refused", "refused"), method="modelo 3D")
        self.assertEqual(phases.warnings(s, TREE), [])
        self.assertIn("attempts: espada 3", phases.summary(s, TREE))
        self.assertIn("modelo 3D", phases.warnings(self.tries("refused", s=s, method="modelo 3D"), TREE)[0])


class StatusTest(unittest.TestCase):
    def test_portuguese_summary(self):
        s = task.mark_step(planned(), 1, True)
        s = phases.record_verify(s, OTHER, True)
        s = task.add_bug(s, "barra some")
        self.assertEqual(phases.summary(s, TREE, "pt-BR"), [
            "acme/game#12 · Barra de vida",
            "fase: entrada · risco: médio",
            "passos: 1 de 2 feitos",
            "verify: verde, mas o código mudou depois · revisão: não rodou",
            "achados abertos: 0 · bugs abertos: 1",
            "próxima fase: verificação, falta o passo 2",
        ])

    def test_summary_counts_what_asked_for_fixes(self):
        s = state()
        self.assertNotIn("asked for fixes", "\n".join(phases.summary(s, TREE)))
        s = phases.record_review(phases.record_review(s, OTHER, "changes"), TREE, "approved")
        s = ship.record_gate(ship.record_gate(s, "visual", OTHER, False, "mão torta"), "visual", TREE, True, "ok")
        self.assertIn("times it asked for fixes: review 1, gate visual 1", phases.summary(s, TREE))
        self.assertIn("vezes que pediu correção: revisão 1, portão visual 1", phases.summary(s, TREE, "pt-BR"))

    def test_english_summary(self):
        s = task.mark_step(planned(), 1, True)
        s = phases.record_verify(s, OTHER, True)
        s = task.add_bug(s, "barra some")
        self.assertEqual(phases.summary(s, TREE), [
            "acme/game#12 · Barra de vida",
            "phase: intake · risk: medium",
            "steps: 1 of 2 done",
            "verify: green, but the code changed after · review: not run",
            "open findings: 0 · open bugs: 1",
            "next phase: verification, missing step 2",
        ])

    def test_english_gaps_and_done(self):
        s = phases.record_verify(all_done(), TREE, True)
        s = phases.record_review(s, OTHER, "approved")
        s = task.add_finding(task.add_finding(s, "x", "minor", None), "y", "major", None)
        self.assertEqual(phases.summary(s, TREE)[-1],
                         "next phase: delivery, missing review approved on the current code and findings 1 and 2")
        s = phases.record_review(task.resolve_finding(task.resolve_finding(s, 1), 2), TREE, "approved")
        self.assertEqual(phases.summary(s, TREE)[-1], "ready to ship")

    def test_adopted_task_agrees_with_next(self):
        s, _ = phases.enter(state(), "review", TREE)  # no brief, no plan: the skip waives them
        self.assertEqual(phases.next_info(s, TREE)["missing"], ["verify green on the current code"])
        self.assertEqual(phases.summary(s, TREE)[-1], "next phase: review, missing verify green on the current code")
        s = task.add_step(s, "um", [], None)
        self.assertEqual(phases.next_info(s, TREE)["missing"], ["steps open: 1"])
        self.assertEqual(phases.summary(s, TREE)[-1], "next phase: verification, missing step 1")

    def test_several_gaps_and_done(self):
        s = phases.record_verify(all_done(), TREE, True)
        s = phases.record_review(s, OTHER, "approved")
        s = task.add_finding(task.add_finding(s, "x", "minor", None), "y", "major", None)
        self.assertEqual(phases.summary(s, TREE, "pt-BR")[-1],
                         "próxima fase: entrega, falta revisão aprovada no código atual e os achados 1 e 2")
        s = phases.record_review(task.resolve_finding(task.resolve_finding(s, 1), 2), TREE, "approved")
        self.assertEqual(phases.summary(s, TREE, "pt-BR")[-1], "pronta para entregar")


if __name__ == "__main__":
    unittest.main()
