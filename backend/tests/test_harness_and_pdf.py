import io

from PIL import Image

from app.docs.pdf import image_to_pdf
from app.harness.loop import Level, Verdict, run_step


async def test_harness_retries_with_feedback_then_commits():
    seen = []

    async def act(attempt, feedback):
        seen.append(list(feedback))
        return attempt

    out = await run_step("t", "C1", act, lambda v: Verdict(v >= 2, "too small"), max_retries=3)
    assert out.level == Level.COMMIT and out.value == 2 and seen == [[], ["too small"]]


async def test_harness_escalates_after_budget():
    async def act(attempt, feedback):
        raise RuntimeError("boom")

    out = await run_step("t", "C1", act, lambda v: Verdict(True), max_retries=3)
    assert out.level == Level.L2_ESCALATE and out.attempts == 3


async def test_harness_human_is_immediate():
    async def act(attempt, feedback):
        return 1

    out = await run_step("t", "C1", act, lambda v: Verdict(False, "otp", needs_human=True))
    assert out.level == Level.L3_HUMAN and out.attempts == 1


def test_pdf_under_200kb():
    img = Image.effect_noise((3000, 4000), 80).convert("RGB")  # worst case: incompressible noise
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=95)
    pdf = image_to_pdf(buf.getvalue(), 200 * 1024)
    assert pdf.startswith(b"%PDF") and len(pdf) <= 200 * 1024
