"""Text the user reads (issue comment, PR body, chat summary), in the project language.

The language is the `language` field of the project config: "en" (default) or "pt-BR". Text for agents
(TOON, CLI messages, hidden JSON) is always English and does not come from here.
"""
from __future__ import annotations

from typing import Optional

LANGUAGES = ("en", "pt-BR")
DEFAULT = "en"


def language(cfg: Optional[dict]) -> str:
    lang = (cfg or {}).get("language", DEFAULT)
    return lang if lang in LANGUAGES else DEFAULT


PHASE = {
    "en": {
        "intake": "intake", "brief": "brief", "plan": "plan", "implement": "implementation",
        "verify": "verification", "review": "review", "ship": "delivery",
    },
    "pt-BR": {
        "intake": "entrada", "brief": "brief", "plan": "plano", "implement": "implementação",
        "verify": "verificação", "review": "revisão", "ship": "entrega",
    },
}
RISK = {
    "en": {"low": "low", "medium": "medium", "high": "high"},
    "pt-BR": {"low": "baixo", "medium": "médio", "high": "alto"},
}
SEVERITY = {
    "en": {"blocker": "blocks", "major": "serious", "minor": "minor"},
    "pt-BR": {"blocker": "bloqueia", "major": "grave", "minor": "leve"},
}

TEXT = {
    "en": {
        # issue comment
        "head": "**makeitso** · phase: **{phase}** · risk: {risk}",
        "goal": "Goal",
        "d_before": "Today",
        "d_after": "After",
        "d_who": "Who notices",
        "d_see": "How to see it",
        "d_proof": "Proof",
        "d_approach": "Approach",
        "d_dropped": "Left out",
        "d_decisions": "Decisions",
        "d_waiting": "Design waiting for approval",
        "steps": "Steps",
        "checks": "Verify: {verify} · Review: {review}",
        "open_counts": "Open findings: {findings} · Open bugs: {bugs}",
        "footer": "Updated at {time} UTC by makeitso. Edits made by hand here do not count: use makeitso.",
        "green": "green",
        "red": "red",
        "approved": "approved",
        "changes": "asked for changes",
        "at": "{word} at `{sha}`",
        # chat summary
        "s_phase_risk": "phase: {phase} · risk: {risk}",
        "s_steps": "steps: {done} of {total} done",
        "s_checks": "verify: {verify} · review: {review}",
        "s_open_counts": "open findings: {findings} · open bugs: {bugs}",
        "s_failed": "times it asked for fixes: {counts}",
        "s_gate": "gate {name}",
        "s_by_user": "found by the user: {n}",
        "s_missed": "missed by gate {name}: {n}",
        "s_attempts": "attempts: {counts}",
        "s_unchecked": "gate {name} not checked: {note}",
        "s_next": "next phase: {phase}, missing {missing}",
        "s_ready": "ready to ship",
        "never": "not run",
        "stale": "{word}, but the code changed after",
        "and": " and ",
        "m_brief": "the brief",
        "m_design": "the design approved",
        "m_plan": "a plan with at least one step",
        "m_step": "step {ids}",
        "m_steps": "steps {ids}",
        "m_verify": "verify green on the current code",
        "m_review": "review approved on the current code",
        "m_finding": "finding {ids}",
        "m_findings": "findings {ids}",
        "m_gate": "gate {ids} passed on the current code",
        "m_criterion": "evidence for criterion {ids}",
        "m_criteria": "evidence for criteria {ids}",
        "p_criteria": "Criteria nobody saw working",
        "p_not_seen": "**Not checked**: {criterion} ({note})",
        "m_gates": "gates {ids} passed on the current code",
        # PR body
        "task": "Task",
        "verify": "Verify",
        "review": "Review",
        "p_never": "**not run**",
        "p_here": "{word} on this PR's code",
        "p_top": "{word} on the code of the top of the stack",
        "p_stack": "Stack {pos}/{n}: {prs}",
        "p_stack_top": "Stack: verify, review and gates count on the top branch, `{branch}`, which holds every PR",
        "p_other": "{word}, but **on other code**",
        "p_findings": "Open findings",
        "p_bugs": "Open bugs",
        "p_open": "Known and not settled",
        "p_gate": "Gate **{name}** {why} (touches {files})",
        "why_never ran": "did not run",
        "why_failed": "failed",
        "why_not checked": "was not fully checked",
        "p_unchecked": "**Not checked** ({name}): {note}",
        "why_ran on other code": "ran on other code",
        "p_skips": "Skipped phases",
        "files_more": " and {n} more",
        "b_goal": "Goal",
        "b_done": "Done when",
        "b_steps": "Steps",
    },
    "pt-BR": {
        "head": "**makeitso** · fase: **{phase}** · risco: {risk}",
        "goal": "Objetivo",
        "d_before": "Hoje",
        "d_after": "Depois",
        "d_who": "Quem percebe",
        "d_see": "Como ver",
        "d_proof": "Prova",
        "d_approach": "Caminho",
        "d_dropped": "Descartado",
        "d_decisions": "Decisões",
        "d_waiting": "Projeto esperando aprovação",
        "steps": "Passos",
        "checks": "Verify: {verify} · Revisão: {review}",
        "open_counts": "Achados abertos: {findings} · Bugs abertos: {bugs}",
        "footer": "Atualizado em {time} UTC pelo makeitso. Mudanças feitas à mão aqui não valem: use o makeitso.",
        "green": "verde",
        "red": "vermelho",
        "approved": "aprovada",
        "changes": "pediu ajustes",
        "at": "{word} em `{sha}`",
        "s_phase_risk": "fase: {phase} · risco: {risk}",
        "s_steps": "passos: {done} de {total} feitos",
        "s_checks": "verify: {verify} · revisão: {review}",
        "s_open_counts": "achados abertos: {findings} · bugs abertos: {bugs}",
        "s_failed": "vezes que pediu correção: {counts}",
        "s_gate": "portão {name}",
        "s_by_user": "achados pelo usuário: {n}",
        "s_missed": "passaram pelo portão {name}: {n}",
        "s_attempts": "tentativas: {counts}",
        "s_unchecked": "portão {name} não conferido: {note}",
        "s_next": "próxima fase: {phase}, falta {missing}",
        "s_ready": "pronta para entregar",
        "never": "não rodou",
        "stale": "{word}, mas o código mudou depois",
        "and": " e ",
        "m_brief": "o brief",
        "m_design": "o projeto aprovado",
        "m_plan": "um plano com pelo menos um passo",
        "m_step": "o passo {ids}",
        "m_steps": "os passos {ids}",
        "m_verify": "verify verde no código atual",
        "m_review": "revisão aprovada no código atual",
        "m_finding": "o achado {ids}",
        "m_findings": "os achados {ids}",
        "m_gate": "o portão {ids} aprovado no código atual",
        "m_criterion": "evidência do critério {ids}",
        "m_criteria": "evidência dos critérios {ids}",
        "p_criteria": "Critérios que ninguém viu funcionando",
        "p_not_seen": "**Não conferido**: {criterion} ({note})",
        "m_gates": "os portões {ids} aprovados no código atual",
        "task": "Tarefa",
        "verify": "Verify",
        "review": "Revisão",
        "p_never": "**não rodou**",
        "p_here": "{word} no código deste PR",
        "p_top": "{word} no código do topo da stack",
        "p_stack": "Stack {pos}/{n}: {prs}",
        "p_stack_top": "Stack: verify, review e gates valem na branch do topo, `{branch}`, que contém todos os PRs",
        "p_other": "{word}, mas **em outro código**",
        "p_findings": "Achados abertos",
        "p_bugs": "Bugs abertos",
        "p_open": "Conhecido e sem destino",
        "p_gate": "Portão **{name}** {why} (mexe em {files})",
        "why_never ran": "não rodou",
        "why_failed": "falhou",
        "why_not checked": "não foi conferido por completo",
        "p_unchecked": "**Não conferido** ({name}): {note}",
        "why_ran on other code": "rodou em outro código",
        "p_skips": "Fases puladas",
        "files_more": " e mais {n}",
        "b_goal": "Objetivo",
        "b_done": "Pronto quando",
        "b_steps": "Passos",
    },
}


def t(lang: str, key: str, **kw) -> str:
    text = TEXT[lang][key]
    return text.format(**kw) if kw else text
