from oresme.harness.coach import MAX_COACH_QUESTIONS, plan_questions, run_coach
from oresme import cli


def test_coach_defaults_have_explicit_provenance_without_provider():
    result = run_coach("a small desk lamp", use_defaults=True)
    assert result.questions
    assert all(answer["source"] == "default" for answer in result.answers)
    for answer in result.answers:
        assert answer["provenance"] in {"domain_default", "inferred"}
    for requirement in result.brief.requirements:
        assert requirement["provenance"] != "user_stated"
    assert "Load:" in result.ideal_prompt or "Process and material:" in result.ideal_prompt


def test_coach_user_answers_are_user_stated_and_defaults_remain_labelled():
    prompt = "a small desk lamp"
    questions = plan_questions(prompt)
    assert questions
    result = run_coach(prompt, answers={questions[0].topic: "supports 2 kg"}, use_defaults=True)
    assert result.answers[0]["source"] == "user"
    assert result.answers[0]["provenance"] == "user_stated"
    requirements = result.brief.requirements
    assert any(r["provenance"] == "user_stated" for r in requirements)
    assert any(r["provenance"] in {"domain_default", "inferred"} for r in requirements)


def test_coach_caps_ranked_questions_at_five():
    prompt = "build a robot"
    assert len(plan_questions(prompt)) <= MAX_COACH_QUESTIONS == 5
    assert len(plan_questions(prompt, max_q=99)) == MAX_COACH_QUESTIONS


def test_root_cli_routes_app_coach_plan_review(monkeypatch):
    calls = []

    class AppCLI:
        @staticmethod
        def main(argv):
            calls.append(argv)
            return 17

    monkeypatch.setattr("oresme.app.cli.main", AppCLI.main)
    for command in ("coach", "plan", "review"):
        assert cli.main([command, "fixture"]) == 17
    assert calls == [["coach", "fixture"], ["plan", "fixture"], ["review", "fixture"]]


# ---- additions: selection, skipping, scorer, robot scope, experiment ----
from oresme.harness.coach import detected, scope_limits  # noqa: E402
from oresme.harness.prompt_quality import prompt_quality  # noqa: E402


def test_answered_topics_are_skipped_and_ranking_is_deterministic():
    p = "I need a wall hook that holds 8 kg, I'll print it in PETG"
    topics = [q.topic for q in plan_questions(p)]
    assert "load" not in topics and "process" not in topics
    assert topics == [q.topic for q in plan_questions(p)]
    assert all(q.default and q.why for q in plan_questions(p))


def test_ideal_prompt_scores_higher_and_answers_are_detected():
    r = run_coach("i need a shelf bracket", use_defaults=True)
    assert r.quality_after["score"] > r.quality_before["score"]
    assert {q.topic for q in r.questions} <= detected(r.ideal_prompt)


def test_prompt_quality_penalises_vague_and_lists_three_improvements():
    q = prompt_quality("make a cool impressive desk lamp")
    assert "cool" in q["ambiguity"] and len(q["top_improvements"]) == 3 and q["missing_critical"]
    assert prompt_quality("L-bracket 3 mm thick, holds 10 kg, M4 screws, PETG, indoor, under 120 mm")["score"] > q["score"]


def test_robot_questions_and_honest_scope():
    topics = [x.topic for x in plan_questions("a biped humanoid robot")]
    assert {"dof", "actuator"} & set(topics) or "scope" in topics
    assert any("NOT simulate ground contact" in n for n in scope_limits("a humanoid robot"))
    r = run_coach("a humanoid robot", use_defaults=True)
    assert any(x.startswith("Scope limit") for x in r.brief.risks)


def test_experiment_variants_offline():
    import importlib.util
    import pathlib
    spec = importlib.util.spec_from_file_location("phrasing_experiment", pathlib.Path(__file__).parents[1] / "lab" / "phrasing_experiment.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    v = m.build_variants()
    assert len(v) == 6 and all(set(x) == set(m.VARIANTS) for x in v.values())


def test_dof_default_is_one_concrete_choice_not_a_menu():
    """camp6: the coach-refined 'robot arm' prompt carried '6 DOF ... or one leg (4 for ...)', an unresolved menu the design agent had to guess from."""
    from oresme.harness.coach import _GENERIC_DEFAULT
    text = _GENERIC_DEFAULT["dof"][0]
    assert " or " not in text and "4 powered DOF" in text
