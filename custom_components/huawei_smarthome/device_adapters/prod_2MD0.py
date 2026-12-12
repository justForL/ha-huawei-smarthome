"""User-contributed protocol for Huawei product 2MD0 (720智能空气净化加湿一体机).

设备类型: 空气净化器 (deviceTypeId 013), 型号 SZM1200
制造商: 柒贰零 (720), protocolType=WiFi, uiType=H5
Profile: https://smarthome-drcn.dbankcdn.com/device/guide/2MD0/2MD0.json

写命令证据来自官方 App H5 插件 (device/guide/2MD0/h5_001/ main bundle)
的 ``$store.dispatch("setDevInfo", {sid:{field:value}})`` 调用点:

    电源       {switch:{on:0/1}}
    加湿开关   {aromaSwitch:{on:0/1}}          (openAroma)
    目标湿度   {humidity:{target:30..90}}      (onHumChange)
    风速档位   {fan:{gear:1..4}}               (onGearChange/gearStepClick)
    自动风速   {fan:{autoFanSwitch:0/1}}       (autoFanClick)
    模式       {mode:{mode:1自动/2睡眠/100节能}} (auto/sleep/smartClick)
               手动=0 为 Profile 枚举, H5 靠改档位进入手动, 未见直写 0.
    负离子     {anionSwitch:{on:0/1}}          (anionClick)
    童锁       {childLockSwitch:{on:0/1}}
    氛围灯     {ambientLight:{level:0低/1中/2强}} 或
               {lightSwitch:{lightSwitch:0}}(关) (getItemVal)

读数实测 (2026-12-13, MQTT deviceDataChanged):
    humidity.current/target, pm25.current, temperature.current,
    userInformations.remainWater/workStatus, cav.current,
    filterElement1/2/3.leftPercentage/leftTime/alarm,
    faultDetection.code/status.

未暴露:
    userFunctions.screenSwitch/keytoneSwitch/autoAirDry: 极性/编码
        (autoAirDry 写 192/68) 未完全确认, 先不做.
    stbyMonitor 阈值, timer, netInfo, update, city.code: 二级设置/诊断.
    weight.weight: Profile 标 μg 但实测值量级存疑, 先不做.
    cav.current 按同品牌 720 净化器惯例 *1000 换算为 m³, 待与 App 显示核对.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_MODE_OPTIONS: tuple[str, ...] = ("手动", "自动", "睡眠", "节能")
_MODE_VALUES: dict[str, int] = {"手动": 0, "自动": 1, "睡眠": 2, "节能": 100}

_AIR_QUALITY_LABELS: dict[int, str] = {0: "未知", 1: "优", 2: "良", 3: "差", 4: "差"}

_WORK_STATUS_LABELS: dict[int, str] = {
    0: "已关闭",
    1: "纯净化",
    2: "加湿净化中",
    3: "待机",
    4: "风干中",
    5: "假日模式中",
}

_FAULT_CODES: dict[int, str] = {
    0: "正常",
    100: "后仓门盖未关闭",
    101: "净化滤芯剩余不足10%",
    102: "净化滤芯已耗尽",
    200: "水箱未安装到位",
    201: "加湿滤芯剩余不足10%",
    202: "加湿滤芯已耗尽",
    203: "顶部出风格栅未安装到位",
    204: "加湿滤芯需清洗",
    205: "水已耗尽",
}

_LIGHT_OPTIONS: tuple[str, ...] = ("关", "低", "中", "强")
_LIGHT_VALUES: dict[str, int] = {"低": 0, "中": 1, "强": 2}

_FAN_MIN_GEAR = 1
_FAN_MAX_GEAR = 4
_FAN_PERCENTAGE_STEP = 25
_FAN_PRESET_AUTO = "自动"
_FAN_PRESET_MANUAL = "手动"

_HUMIDITY_MIN = 30
_HUMIDITY_MAX = 90


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        token = value.strip().casefold()
        if token in {"1", "true", "on"}:
            return True
        if token in {"0", "false", "off"}:
            return False
        return None
    if isinstance(value, (int, float)):
        if value == 1:
            return True
        if value == 0:
            return False
    return None


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int(value: Any) -> int | None:
    number = _number(value)
    return int(round(number)) if number is not None else None


def _label(labels: Mapping[int, str], value: Any) -> str | None:
    number = _as_int(value)
    return labels.get(number) if number is not None else None


def _fault_label(value: Any) -> str:
    number = _as_int(value)
    if number is None:
        return "未知"
    return _FAULT_CODES.get(number, f"未定义故障码 {number}")


def _mode_label(value: Any) -> str | None:
    number = _as_int(value)
    for label, code in _MODE_VALUES.items():
        if code == number:
            return label
    return None


def _light_label(context: DeviceContext) -> str | None:
    if _as_bool(context.value("lightSwitch", "lightSwitch")) is False:
        return "关"
    level = _as_int(context.value("ambientLight", "level"))
    for label, code in _LIGHT_VALUES.items():
        if code == level:
            return label
    return None


def _gear_percentage(value: Any) -> int | None:
    gear = _as_int(value)
    if gear is None:
        return None
    gear = max(_FAN_MIN_GEAR, min(_FAN_MAX_GEAR, gear))
    return gear * _FAN_PERCENTAGE_STEP


def _cav_m3(value: Any) -> float | None:
    number = _number(value)
    return round(number * 1000, 1) if number is not None else None


# ---- 写动作 --------------------------------------------------------------

def _switch_action(sid: str, field: str, value: int):
    async def _action(context: DeviceContext, _data: Mapping[str, Any]) -> None:
        await context.async_send_service(sid, {field: value})

    return _action


async def _select_mode(context: DeviceContext, data: Mapping[str, Any]) -> None:
    value = _MODE_VALUES.get(str(data.get("option")))
    if value is None:
        raise ValueError(f"unsupported 2MD0 mode: {data.get('option')}")
    await context.async_send_service("mode", {"mode": value})


async def _select_light(context: DeviceContext, data: Mapping[str, Any]) -> None:
    option = str(data.get("option"))
    if option == "关":
        await context.async_send_service("lightSwitch", {"lightSwitch": 0})
        return
    value = _LIGHT_VALUES.get(option)
    if value is None:
        raise ValueError(f"unsupported 2MD0 ambient light: {option}")
    await context.async_send_service("ambientLight", {"level": value})


async def _humidify_target(context: DeviceContext, data: Mapping[str, Any]) -> None:
    target = _as_int(data.get("humidity"))
    if target is None:
        raise ValueError("2MD0 humidity target is required")
    target = max(_HUMIDITY_MIN, min(_HUMIDITY_MAX, target))
    await context.async_send_service("humidity", {"target": target})


async def _fan_set_percentage(
    context: DeviceContext, data: Mapping[str, Any]
) -> None:
    percentage = _number(data.get("percentage"))
    if percentage is None:
        raise ValueError("2MD0 fan percentage is required")
    gear = round(percentage / _FAN_PERCENTAGE_STEP)
    gear = max(_FAN_MIN_GEAR, min(_FAN_MAX_GEAR, gear))
    await context.async_send_service("fan", {"gear": gear})


async def _fan_set_preset(context: DeviceContext, data: Mapping[str, Any]) -> None:
    preset = str(data.get("preset_mode"))
    if preset == _FAN_PRESET_AUTO:
        await context.async_send_service("fan", {"autoFanSwitch": 1})
    elif preset == _FAN_PRESET_MANUAL:
        await context.async_send_service("fan", {"autoFanSwitch": 0})
    else:
        raise ValueError(f"unsupported 2MD0 fan preset: {preset}")


class Product2MD0Adapter:
    """2MD0 720 智能空气净化加湿一体机 SZM1200 适配器。"""

    prod_id = "2MD0"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        if context.profile is None:
            return ()

        specs: list[EntitySpec] = []

        def add_switch(key, name, sid, field="on", category=None):
            if not context.has_service(sid):
                return
            specs.append(
                EntitySpec(
                    platform="switch",
                    key=key,
                    name=name,
                    state=lambda ctx, _sid=sid, _field=field: {
                        "is_on": _as_bool(ctx.value(_sid, _field))
                    },
                    actions={
                        "turn_on": _switch_action(sid, field, 1),
                        "turn_off": _switch_action(sid, field, 0),
                    },
                    metadata={"entity_category": category} if category else {},
                )
            )

        add_switch("power", "电源", "switch")
        add_switch("anion", "负离子", "anionSwitch")
        add_switch("child_lock", "童锁", "childLockSwitch", category="config")
        add_switch("monitoring", "监测模式", "monitoringSwitch", category="config")

        if context.has_service("mode"):
            specs.append(
                EntitySpec(
                    platform="select",
                    key="mode",
                    name="模式",
                    state=lambda ctx: {
                        "current_option": _mode_label(ctx.value("mode", "mode"))
                    },
                    metadata={"options": list(_MODE_OPTIONS)},
                    actions={"select_option": _select_mode},
                )
            )

        if context.has_service("ambientLight"):
            specs.append(
                EntitySpec(
                    platform="select",
                    key="ambient_light",
                    name="氛围灯亮度",
                    state=lambda ctx: {"current_option": _light_label(ctx)},
                    metadata={"options": list(_LIGHT_OPTIONS)},
                    actions={"select_option": _select_light},
                )
            )

        if context.has_service("aromaSwitch") and context.has_service("humidity"):
            specs.append(
                EntitySpec(
                    platform="humidifier",
                    key="humidifier",
                    name="加湿",
                    state=lambda ctx: {
                        "is_on": _as_bool(ctx.value("aromaSwitch", "on")),
                        "current_humidity": _as_int(ctx.value("humidity", "current")),
                        "target_humidity": _as_int(ctx.value("humidity", "target")),
                    },
                    metadata={
                        "device_class": "humidifier",
                        "min_humidity": _HUMIDITY_MIN,
                        "max_humidity": _HUMIDITY_MAX,
                    },
                    actions={
                        "turn_on": _switch_action("aromaSwitch", "on", 1),
                        "turn_off": _switch_action("aromaSwitch", "on", 0),
                        "set_humidity": _humidify_target,
                    },
                )
            )

        if context.has_service("fan"):
            specs.append(
                EntitySpec(
                    platform="fan",
                    key="fan_speed",
                    name="风速",
                    state=lambda ctx: {
                        "is_on": _as_bool(ctx.value("switch", "on")),
                        "percentage": _gear_percentage(ctx.value("fan", "gear")),
                        "preset_mode": (
                            _FAN_PRESET_AUTO
                            if _as_bool(ctx.value("fan", "autoFanSwitch"))
                            else _FAN_PRESET_MANUAL
                        ),
                    },
                    metadata={
                        "supports_percentage": True,
                        "percentage_step": _FAN_PERCENTAGE_STEP,
                        "preset_modes": [_FAN_PRESET_AUTO, _FAN_PRESET_MANUAL],
                    },
                    actions={
                        "turn_on": _switch_action("switch", "on", 1),
                        "turn_off": _switch_action("switch", "on", 0),
                        "set_percentage": _fan_set_percentage,
                        "set_preset_mode": _fan_set_preset,
                    },
                )
            )

        def add_sensor(key, name, sid, field, convert=_as_int, metadata=None):
            if not context.has_service(sid):
                return
            specs.append(
                EntitySpec(
                    platform="sensor",
                    key=key,
                    name=name,
                    state=lambda ctx, _sid=sid, _field=field, _convert=convert: {
                        "native_value": _convert(ctx.value(_sid, _field))
                    },
                    metadata=metadata or {},
                )
            )

        add_sensor(
            "pm25", "PM2.5", "pm25", "current",
            metadata={"device_class": "pm25", "state_class": "measurement",
                      "unit": "µg/m³"},
        )
        add_sensor(
            "temperature", "温度", "temperature", "current", convert=_number,
            metadata={"device_class": "temperature",
                      "state_class": "measurement", "unit": "°C"},
        )
        add_sensor(
            "humidity", "湿度", "humidity", "current",
            metadata={"device_class": "humidity", "state_class": "measurement",
                      "unit": "%"},
        )
        add_sensor(
            "air_quality", "空气质量", "airQuality", "level",
            convert=lambda v: _label(_AIR_QUALITY_LABELS, v),
        )
        add_sensor(
            "water_level", "剩余水量", "userInformations", "remainWater",
            metadata={"state_class": "measurement", "unit": "%"},
        )
        add_sensor(
            "work_status", "工作状态", "userInformations", "workStatus",
            convert=lambda v: _label(_WORK_STATUS_LABELS, v),
        )
        add_sensor(
            "clean_air_total", "洁净空气总量", "cav", "current",
            convert=_cav_m3,
            metadata={"state_class": "total_increasing", "unit": "m³"},
        )
        add_sensor(
            "outdoor_pm25", "户外 PM2.5", "city", "outdoorPm25",
            metadata={"state_class": "measurement", "unit": "µg/m³",
                      "entity_category": "diagnostic"},
        )

        for sid, key, label in (
            ("filterElement1", "filter_purify", "净化滤芯"),
            ("filterElement2", "filter_humidify", "加湿滤芯"),
            ("filterElement3", "filter_cleaning", "加湿清洗提醒"),
        ):
            if not context.has_service(sid):
                continue

            def _filter_state(device: DeviceContext, _sid: str = sid):
                return {
                    "native_value": _as_int(device.value(_sid, "leftPercentage")),
                    "extra_state_attributes": {
                        "remaining_hours": _as_int(device.value(_sid, "leftTime")),
                        "alarm": _as_bool(device.value(_sid, "alarm")),
                    },
                }

            specs.append(
                EntitySpec(
                    platform="sensor",
                    key=key,
                    name=label,
                    state=_filter_state,
                    metadata={
                        "state_class": "measurement",
                        "unit": "%",
                        "entity_category": "diagnostic",
                    },
                )
            )

        if context.has_service("faultDetection"):
            specs.append(
                EntitySpec(
                    platform="binary_sensor",
                    key="fault",
                    name="故障",
                    state=lambda ctx: {
                        "is_on": _as_bool(ctx.value("faultDetection", "status"))
                    },
                    metadata={
                        "device_class": "problem",
                        "entity_category": "diagnostic",
                    },
                )
            )
            specs.append(
                EntitySpec(
                    platform="sensor",
                    key="fault_code",
                    name="故障码",
                    state=lambda ctx: {
                        "native_value": _fault_label(
                            ctx.value("faultDetection", "code")
                        )
                    },
                    metadata={"entity_category": "diagnostic"},
                )
            )

        return tuple(specs)


ADAPTER = Product2MD0Adapter()
