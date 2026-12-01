"""PF400 movements using the configured team's existing teach points."""

from unitelabs.sdk import Client

from shared.devices import DEVICE_SETS, check_device, current_device_set

PATH = ("SAFE", "TRANSITION", "APPROACH", "NEST")
JOINTS = ("column", "shoulder", "elbow", "wrist", "rail")


def station_names(suffix):
    return {
        **{station: f"PLATE STAND - {suffix} - {station}" for station in ("IN_1", "IN_2", "OUT_1", "OUT_2")},
        "BIOSHAKE": f"BIOSHAKE 3000-T ELM - {suffix}",
        "READER": f"INFINITE 200 PRO - {suffix} - CARRIER",
        "VSPIN_LOADER": f"MICROPLATE CENTRIFUGE - {suffix} - ACCESS2 STAGE",
    }


async def get_robot():
    suffix = DEVICE_SETS[current_device_set()]
    service_id = check_device(f"PF400 750 mm, extended reach, on rail - {suffix}")
    client = Client()
    devices = await client.list_devices(auto=True)
    robot_id = next(device.id for device in devices if service_id in (device.server_uuids or []))
    points = {point.name: point for point in await client.list_teach_points(robot_id, auto=True)}
    return await client.get_service(service_id), points, station_names(suffix.upper())


async def home():
    suffix = DEVICE_SETS[current_device_set()]
    service_id = check_device(f"PF400 750 mm, extended reach, on rail - {suffix}")
    await (await Client().get_service(service_id)).movement_controller.home()


async def follow(robot, poses):
    for pose in poses:
        await robot.joint_movement_controller.move_to_with_rail(profile=5, **pose)


def poses_for(points, name):
    result = []
    for kind in PATH:
        joints = points[f"{kind}_{name}"].joints
        result.append({joint: float(joints[joint]) for joint in JOINTS})
    return result


async def transfer(source, destination):
    robot, points, names = await get_robot()
    pickup = poses_for(points, names[source])
    dropoff = poses_for(points, names[destination])
    await follow(robot, pickup)
    await robot.gripper_controller.grab(width=124.0, speed=50.0, force=10.0)
    await follow(robot, reversed(pickup[:-1]))
    await follow(robot, dropoff)
    await robot.gripper_controller.release(width=133.0, speed=50.0)
    await follow(robot, reversed(dropoff[:-1]))
