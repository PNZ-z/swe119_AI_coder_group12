# Peining Zhang, peiniz1@uci.edu
"""Check that the shared prompts keep user-named features such as payment."""

from ai_coder.shared.prompts import DEMO_SCOPE, REQUIREMENTS_INSTRUCTIONS


def test_scope_no_longer_drops_named_features():
    """The old wording told the model to leave optional features out of the demo."""
    assert "Keep optional features out" not in DEMO_SCOPE
    assert "every feature the user explicitly names" in DEMO_SCOPE


def test_named_capabilities_become_requirements_not_assumptions():
    """Payment was previously moved into assumptions; it must be its own requirement."""
    assert "must become its own requirement" in REQUIREMENTS_INSTRUCTIONS
    assert "never reduce a named capability to an assumption" in REQUIREMENTS_INSTRUCTIONS
    assert "only when needed by that flow" not in REQUIREMENTS_INSTRUCTIONS


def test_payment_is_a_simulated_ui_with_a_mock_endpoint():
    """Payment gets a visible page section but no real processing."""
    assert "simulated payment section" in REQUIREMENTS_INSTRUCTIONS
    assert "POST /api/orders/{id}/pay" in REQUIREMENTS_INSTRUCTIONS
    assert "no real payment processing" in REQUIREMENTS_INSTRUCTIONS
    assert "simulated payment, and viewing its status" in REQUIREMENTS_INSTRUCTIONS
