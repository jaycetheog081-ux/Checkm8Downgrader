"""Known OTA targets and per-model restore metadata."""

from __future__ import annotations

from dataclasses import dataclass

from .devices import SUPPORTED_MODELS, ModelSpec

TARGET_VERSION = "10.3.3"
TARGET_BUILD = "14G60"
TARGET_OTA_BUILD_ALIASES = {"14G60", "14G6060"}


@dataclass(frozen=True)
class Target:
    model: str
    name: str
    version: str
    build: str
    board: str
    ibss_family: str
    sep_file: str
    baseband: bool
    boardconfig: str | None
    manifest_name: str
    ibss_entry: str
    ibec_entry: str
    ibss_patch_name: str
    ibec_patch_name: str
    baseband_entry: str = "Firmware/Mav7Mav8-7.60.00.Release.bbfw"


def target_for(model: str) -> Target | None:
    spec: ModelSpec | None = next((s for s in SUPPORTED_MODELS.values() if s.model == model), None)
    if spec is None:
        return None
    ibss = f"iBSS.{spec.ibss_family}.RELEASE.im4p"
    ibec = f"iBEC.{spec.ibss_family}.RELEASE.im4p"
    return Target(
        model=spec.model,
        name=spec.name,
        version=TARGET_VERSION,
        build=TARGET_BUILD,
        board=spec.board,
        ibss_family=spec.ibss_family,
        sep_file=spec.sep_file,
        baseband=spec.baseband,
        boardconfig=spec.boardconfig,
        manifest_name=f"BuildManifest_{spec.model}_10.3.3.plist",
        ibss_entry=f"Firmware/dfu/{ibss}",
        ibec_entry=f"Firmware/dfu/{ibec}",
        ibss_patch_name=f"iBSS.{spec.ibss_family}.RELEASE.patch",
        ibec_patch_name=f"iBEC.{spec.ibss_family}.RELEASE.patch",
    )


def all_targets() -> list[Target]:
    return [t for t in (target_for(spec.model) for spec in SUPPORTED_MODELS.values()) if t is not None]


@dataclass(frozen=True)
class ShshModel:
    model: str
    name: str
    family: str
    boards: tuple[str, ...]


# A7-A10 checkm8 devices supported by the SHSH2 restore screen.
SHSH_MODELS: dict[str, ShshModel] = {
    "iPhone6,1": ShshModel("iPhone6,1", "iPhone 5s (GSM)", "A7", ("n51ap",)),
    "iPhone6,2": ShshModel("iPhone6,2", "iPhone 5s (Global)", "A7", ("n53ap",)),
    "iPad4,1": ShshModel("iPad4,1", "iPad Air (Wi-Fi)", "A7", ("j71ap",)),
    "iPad4,2": ShshModel("iPad4,2", "iPad Air (Cellular)", "A7", ("j72ap",)),
    "iPad4,3": ShshModel("iPad4,3", "iPad Air (China)", "A7", ("j73ap",)),
    "iPad4,4": ShshModel("iPad4,4", "iPad mini 2 (Wi-Fi)", "A7", ("j85ap",)),
    "iPad4,5": ShshModel("iPad4,5", "iPad mini 2 (Cellular)", "A7", ("j86ap",)),
    "iPad4,6": ShshModel("iPad4,6", "iPad mini 2 (China)", "A7", ("j87ap",)),
    "iPad4,7": ShshModel("iPad4,7", "iPad mini 3 (Wi-Fi)", "A7", ("j85map",)),
    "iPad4,8": ShshModel("iPad4,8", "iPad mini 3 (Cellular)", "A7", ("j86map",)),
    "iPad4,9": ShshModel("iPad4,9", "iPad mini 3 (China)", "A7", ("j87map",)),
    "iPhone7,1": ShshModel("iPhone7,1", "iPhone 6 Plus", "A8", ("n56ap",)),
    "iPhone7,2": ShshModel("iPhone7,2", "iPhone 6", "A8", ("n61ap",)),
    "iPad5,1": ShshModel("iPad5,1", "iPad mini 4 (Wi-Fi)", "A8", ("j96ap",)),
    "iPad5,2": ShshModel("iPad5,2", "iPad mini 4 (Cellular)", "A8", ("j97ap",)),
    "iPad5,3": ShshModel("iPad5,3", "iPad Air 2 (Wi-Fi)", "A8X", ("j81ap",)),
    "iPad5,4": ShshModel("iPad5,4", "iPad Air 2 (Cellular)", "A8X", ("j82ap",)),
    "iPod7,1": ShshModel("iPod7,1", "iPod touch (6th gen)", "A8", ("n102ap",)),
    "iPhone8,1": ShshModel("iPhone8,1", "iPhone 6s", "A9", ("n71ap", "n71map")),
    "iPhone8,2": ShshModel("iPhone8,2", "iPhone 6s Plus", "A9", ("n66ap", "n66map")),
    "iPhone8,4": ShshModel("iPhone8,4", "iPhone SE (1st gen)", "A9", ("n69ap", "n69uap")),
    "iPad6,3": ShshModel("iPad6,3", "iPad Pro 9.7-inch (Wi-Fi)", "A9X", ("j127ap",)),
    "iPad6,4": ShshModel("iPad6,4", "iPad Pro 9.7-inch (Cellular)", "A9X", ("j128ap",)),
    "iPad6,7": ShshModel("iPad6,7", "iPad Pro 12.9-inch 1st gen (Wi-Fi)", "A9X", ("j98aap",)),
    "iPad6,8": ShshModel("iPad6,8", "iPad Pro 12.9-inch 1st gen (Cellular)", "A9X", ("j99aap",)),
    "iPad6,11": ShshModel("iPad6,11", "iPad (5th gen, Wi-Fi)", "A9", ("j71sap", "j71tap")),
    "iPad6,12": ShshModel("iPad6,12", "iPad (5th gen, Cellular)", "A9", ("j72sap", "j72tap")),
    "iPhone9,1": ShshModel("iPhone9,1", "iPhone 7 (Global)", "A10", ("d10ap",)),
    "iPhone9,2": ShshModel("iPhone9,2", "iPhone 7 Plus (Global)", "A10", ("d11ap",)),
    "iPhone9,3": ShshModel("iPhone9,3", "iPhone 7 (GSM)", "A10", ("d101ap",)),
    "iPhone9,4": ShshModel("iPhone9,4", "iPhone 7 Plus (GSM)", "A10", ("d111ap",)),
    "iPad7,5": ShshModel("iPad7,5", "iPad (6th gen, Wi-Fi)", "A10", ("j71bap",)),
    "iPad7,6": ShshModel("iPad7,6", "iPad (6th gen, Cellular)", "A10", ("j72bap",)),
    "iPad7,11": ShshModel("iPad7,11", "iPad (7th gen, Wi-Fi)", "A10", ("j171ap",)),
    "iPad7,12": ShshModel("iPad7,12", "iPad (7th gen, Cellular)", "A10", ("j172ap",)),
    "iPod9,1": ShshModel("iPod9,1", "iPod touch (7th gen)", "A10", ("n112ap",)),
    "iPad7,1": ShshModel("iPad7,1", "iPad Pro 12.9-inch 2nd gen (Wi-Fi)", "A10X", ("j120ap",)),
    "iPad7,2": ShshModel("iPad7,2", "iPad Pro 12.9-inch 2nd gen (Cellular)", "A10X", ("j121ap",)),
    "iPad7,3": ShshModel("iPad7,3", "iPad Pro 10.5-inch (Wi-Fi)", "A10X", ("j207ap",)),
    "iPad7,4": ShshModel("iPad7,4", "iPad Pro 10.5-inch (Cellular)", "A10X", ("j208ap",)),
}


def shsh_model(model: str) -> ShshModel | None:
    return SHSH_MODELS.get(model)


def shsh_models_for_ipsw(models: list[str] | tuple[str, ...]) -> list[ShshModel]:
    return [SHSH_MODELS[m] for m in models if m in SHSH_MODELS]


def ota_entry_is_target(version: str, buildid: str, signed: bool) -> bool:
    if not signed:
        return False
    if version not in (TARGET_VERSION, f"9.9.{TARGET_VERSION}"):
        return False
    return str(buildid).upper() in TARGET_OTA_BUILD_ALIASES or str(buildid).upper().startswith(TARGET_BUILD)
