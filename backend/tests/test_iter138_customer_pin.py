"""Iter 138 — Customer PIN registration + login flow."""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_public_register_input_accepts_pin():
    """`PublicRegisterIn` accepts an optional 6-digit passcode."""
    from customer_routes import PublicRegisterIn
    # Minimal payload — CustomerIn requires many fields; probe with model_fields.
    assert "pin" in PublicRegisterIn.model_fields
    field = PublicRegisterIn.model_fields["pin"]
    # Optional (defaults to None)
    assert field.default is None


def test_pin_login_input_validates_length():
    from customer_app_routes import PinLoginIn
    from pydantic import ValidationError
    import pytest
    # 6 digits ok
    ok = PinLoginIn(phone="9999999999", pin="123456")
    assert ok.pin == "123456"
    # 5 digits rejected
    with pytest.raises(ValidationError):
        PinLoginIn(phone="9999999999", pin="12345")
    # 7 digits rejected
    with pytest.raises(ValidationError):
        PinLoginIn(phone="9999999999", pin="1234567")


def test_pin_set_input_validates_length():
    from customer_app_routes import PinSetIn
    from pydantic import ValidationError
    import pytest
    PinSetIn(phone="9999999999", otp="111111", new_pin="654321")
    with pytest.raises(ValidationError):
        PinSetIn(phone="9999999999", otp="111111", new_pin="12")
