"""Mix the washed plate on the BioShake."""

from unitelabs.sdk import phase

from shared.steps.bioshake import mix_plate


@phase(name="01: Mix washed plate")
async def phase_mix() -> None:
    await mix_plate(rpm=500, duration_s=60)
