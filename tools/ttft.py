"""Time the model's events on the real DentPlus voice prompt for a few one-line questions.

usage: ttft.py  (env MODEL, EFFORT, THINK=adaptive|omit, REPS)
Warm: one request right before each timed one, as the voice warm-up does.
"""
import asyncio, os, sys, time
sys.path.insert(0, "/Users/ciobanualexandru/recepta/api")
from anthropic import AsyncAnthropic
from app.config import settings
from app import db
from app.repos import KnowledgeBaseRepo
from app.core.prompt import build_system_prompt
from app.core.tools import build_tools
from app.models.conversation import Channel

BIZ = "7157a8a2-b92d-4d91-99e2-68bf34df997f"
QS = ["Bună ziua. Care e programul dumneavoastră?", "Până la ce oră sunteți deschiși vinerea?", "Și sâmbătă?"]
GREET = "Bună ziua, ați sunat la Clinica DentPlus. Cu ce vă pot ajuta?"

async def main():
    await db.connect()
    kb = await KnowledgeBaseRepo().get(BIZ)
    system, tools = build_system_prompt(kb, Channel.VOICE), build_tools(kb)
    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    model = os.environ.get("MODEL", settings.voice_model)
    def params(msgs):
        p = dict(model=model, max_tokens=300, system=system, tools=tools,
                 tool_choice={"type": "auto", "disable_parallel_tool_use": True}, messages=msgs)
        if os.environ.get("THINK", "adaptive") == "adaptive":
            p["thinking"] = {"type": "adaptive"}
        if os.environ.get("EFFORT", "low") != "none":
            p["output_config"] = {"effort": os.environ.get("EFFORT", "low")}
        return p
    for q in QS:
        for rep in range(int(os.environ.get("REPS", "2"))):
            msgs = [{"role": "user", "content": "(apel început)"}, {"role": "assistant", "content": GREET}, {"role": "user", "content": q}]
            w = params(msgs); w["max_tokens"] = 0
            try:
                await client.messages.create(**w)
            except Exception as e:
                print("warm failed", e)
            await asyncio.sleep(0.5)
            t0 = time.perf_counter(); first_text = sentence = think = None; text = ""
            async with client.messages.stream(**params(msgs)) as s:
                async for ev in s:
                    now = time.perf_counter() - t0
                    if ev.type == "content_block_start" and ev.content_block.type == "thinking" and think is None:
                        think = now
                    if ev.type == "content_block_delta" and ev.delta.type == "text_delta":
                        first_text = first_text or now
                        text += ev.delta.text
                        if sentence is None and any(c in text for c in ".?!"):
                            sentence = now
                final = await s.get_final_message()
            done = time.perf_counter() - t0
            kinds = [b.type for b in final.content]
            print(f"{q[:38]:38} gând {('%.2f' % think) if think else '  - '}  primul text {first_text or 0:.2f}  prima frază {sentence or 0:.2f}  gata {done:.2f}  {kinds}  {text[:70]!r}")
    await db.disconnect()

asyncio.run(main())
