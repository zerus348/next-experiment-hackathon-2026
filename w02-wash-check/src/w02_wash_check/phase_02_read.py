"""Load, read and return the plate."""

from statistics import mean

from prefect.input import RunInput
from unitelabs.sdk import phase

from shared.steps.reader import extend_carrier, read_plate_absorbance, retract_carrier
from shared.utils.operator_input import ask_operator, operator_confirm

WELLS = [f"{row}{col}" for row in "ABCDEFGH" for col in range(1, 13)]
WAVELENGTH_NM = 492
BLANK_THRESHOLD_OD = 0.005


class PlateLoaded(RunInput):
    barcode: str


@phase(name="02: Read and return plate")
async def phase_read() -> dict:
    await extend_carrier()
    answer = await ask_operator(
        "Move the washed plate from the BioShake to the extended reader carrier with A1 at the back left. "
        "Enter the plate barcode.",
        PlateLoaded,
    )
    await retract_carrier()
    try:
        readings = await read_plate_absorbance(WELLS, WAVELENGTH_NM)
    finally:
        await extend_carrier()
        await operator_confirm(
            f"Remove plate {answer.barcode} from the extended reader carrier. "
            "Keep the plate with you and confirm the carrier is empty."
        )
        await retract_carrier()

    flagged = [well for well in WELLS if readings[well] > BLANK_THRESHOLD_OD]
    return {
        "protocol": "L1",
        "plate": answer.barcode,
        "wavelength_nm": WAVELENGTH_NM,
        "readings": readings,
        "mean": mean(readings.values()),
        "above_threshold": flagged,
        "passed": not flagged,
    }
