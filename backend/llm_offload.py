"""Run emergentintegrations LLM calls off the event loop (its async send_message calls sync litellm inside)."""
import asyncio

_PATCHED = False


def install(timeout_s: float = 90):
    global _PATCHED
    if _PATCHED:
        return
    try:
        from emergentintegrations.llm.chat import LlmChat
    except ImportError:
        return
    orig = LlmChat.send_message

    async def send_message(self, *args, **kwargs):
        return await asyncio.wait_for(asyncio.to_thread(lambda: asyncio.run(orig(self, *args, **kwargs))), timeout_s)

    LlmChat.send_message = send_message
    _PATCHED = True
