"""A design for tests that need a medium or high risk task past the brief."""
from makeitso import task

DESIGN = {"before": "A lista abre em 4 s", "after": "Abre em 1 s", "who": "Quem tem muitos pedidos",
          "see": "Abrir Pedidos", "proof": "tempo medido em 10 aberturas", "approach": "Uma busca só",
          "dropped": ["cache: dado velho"], "decisions": [{"text": "sem pacote novo", "by": "agent"}],
          "visual": "none"}


def approved(state):
    return task.approve_design(task.set_design(state, DESIGN))
