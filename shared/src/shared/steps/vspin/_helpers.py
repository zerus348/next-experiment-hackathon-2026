"""VSpin and Access2 SDK operations."""

from unitelabs.sdk import Client

from shared.devices import DEVICE_SETS, check_device, current_device_set


async def get_service():
    suffix = DEVICE_SETS[current_device_set()]
    service_id = check_device(f"Microplate Centrifuge - {suffix}")
    return await Client().get_service(service_id)


async def initialize():
    await (await get_service()).device_service.initialize(skip_autoloader=False)


async def load(bucket_number):
    await (await get_service()).autoloader_controller.load(bucket_number=bucket_number)


async def unload(bucket_number):
    await (await get_service()).autoloader_controller.unload(bucket_number=bucket_number)


async def spin(speed, duration, acceleration, deceleration):
    await (await get_service()).centrifuge_controller.start(
        speed=speed, duration=duration, acceleration=float(acceleration), deceleration=float(deceleration)
    )
