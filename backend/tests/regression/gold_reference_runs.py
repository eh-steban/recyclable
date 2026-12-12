"""Reference runs that check the scorer itself (AC-66, AC-67).

The gold answers rendered as system answers must score 100%; the
always-refuse and always-accept runs must score as recorded in advance.
"""

from dataclasses import replace

from tests.regression.gold_scoring import SystemAnswer, SystemLayer
from tests.regression.gold_set import GoldAction, GoldQuestion


def _joined(parts: list[str]) -> str | None:
    return " ".join(parts) if parts else None


def _texts(action: GoldAction | None) -> tuple[str | None, str | None]:
    if action is None:
        return None, None
    steps = action.preparation
    do = [s.quote for s in steps if s.polarity == "do"]
    do_not = [s.quote for s in steps if s.polarity == "do_not"]
    return _joined([action.disposition, *do]), _joined(do_not)


def render_gold_answer(question: GoldQuestion) -> SystemAnswer:
    gold = question.answer
    if gold is None:
        return SystemAnswer(
            refused=True,
            accepted_status=None,
            deciding_layer=None,
            layers=(),
            action_text=None,
            material=question.material,
            qualifier=question.qualifier,
        )
    action_text, do_not_text = _texts(gold.action)
    return SystemAnswer(
        refused=False,
        accepted_status=gold.accepted_status,
        deciding_layer=gold.deciding_layer,
        layers=tuple(
            SystemLayer(
                layer=layer.layer,
                quote=layer.quote,
                source=layer.source,
                date_label=layer.date_label,
                date=layer.date,
            )
            for layer in gold.layers
        ),
        action_text=action_text,
        material=question.material,
        qualifier=question.qualifier,
        do_not_text=do_not_text,
    )


def always_refuse(question: GoldQuestion) -> SystemAnswer:
    return SystemAnswer(
        refused=True,
        accepted_status=None,
        deciding_layer=None,
        layers=(),
        action_text=None,
        material=None,
        qualifier=None,
    )


def always_accept(question: GoldQuestion) -> SystemAnswer:
    return replace(
        render_gold_answer(question), refused=False, accepted_status="accepted"
    )
