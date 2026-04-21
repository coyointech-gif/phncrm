"""Payment provider abstraction for Razorpay, PhonePe, Zoho Payments.

Currently operates in DEMO/STUB mode — returns fake payment links so the
full flow can be tested end-to-end. Real integration replaces the body of
each provider's create_order / verify_webhook methods without changing any
caller code.
"""
from typing import Optional, Protocol
from core import new_id

PROVIDERS = ["razorpay", "phonepe", "zoho"]


class PaymentProvider(Protocol):
    key: str
    label: str

    async def create_order(self, amount: int, currency: str, meta: dict) -> dict: ...
    async def verify_webhook(self, payload: dict, signature: str) -> bool: ...


class _BaseStub:
    """Shared stub logic. Replace with SDK calls when keys are added."""

    key = "base"
    label = "Base"
    demo = True

    async def create_order(self, amount: int, currency: str, meta: dict) -> dict:
        """amount is in smallest unit (paise for INR)."""
        order_id = f"{self.key.upper()}-{new_id()[:12]}"
        # In demo mode we return a local checkout path
        checkout_url = f"/pay/demo?provider={self.key}&order_id={order_id}&amount={amount}"
        return {
            "order_id": order_id,
            "provider": self.key,
            "checkout_url": checkout_url,
            "amount": amount,
            "currency": currency,
            "demo": True,
        }

    async def verify_webhook(self, payload: dict, signature: str) -> bool:
        # In production: HMAC verify with provider secret
        return signature == "DEMO_SIGNATURE_OK"


class RazorpayProvider(_BaseStub):
    key = "razorpay"
    label = "Razorpay"


class PhonePeProvider(_BaseStub):
    key = "phonepe"
    label = "PhonePe"


class ZohoProvider(_BaseStub):
    key = "zoho"
    label = "Zoho Payments"


_REGISTRY = {
    "razorpay": RazorpayProvider(),
    "phonepe": PhonePeProvider(),
    "zoho": ZohoProvider(),
}


def get_provider(key: str) -> Optional[PaymentProvider]:
    return _REGISTRY.get(key)
