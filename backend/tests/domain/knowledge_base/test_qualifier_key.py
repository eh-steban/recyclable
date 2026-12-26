from src.domain.knowledge_base.rule import qualifier_key


def test_qualifier_key_ignores_case_and_spacing() -> None:
    assert qualifier_key("  Up to  5 Gallons ") == "up to 5 gallons"


def test_qualifier_key_treats_blank_as_none() -> None:
    assert qualifier_key(None) is None
    assert qualifier_key("   ") is None
