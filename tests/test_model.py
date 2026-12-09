from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import patch

import pytest

from pymmcore_plus import CMMCorePlus, DeviceType, FocusDirection, find_micromanager
from pymmcore_plus._discovery import discover_mm
from pymmcore_plus.metadata import summary_metadata
from pymmcore_plus.model import AvailableDevice, CoreDevice, Device, Microscope


def test_model_create() -> None:
    model = Microscope()
    assert model.core_device
    assert not model.devices
    assert not list(model.filter_devices("NotADevice"))
    assert not list(model.filter_devices(device_type="Camera"))
    assert not list(model.filter_devices(device_type=DeviceType.Camera))
    assert next(model.filter_devices(device_type=DeviceType.Core)) == model.core_device


def test_model_from_core() -> None:
    core = CMMCorePlus()
    core.loadSystemConfiguration()
    model = Microscope.create_from_core(core)
    assert model.devices
    assert model.available_devices
    assert model.available_serial_devices
    assert not model.assigned_com_ports
    hash(model.devices[0])
    hash(model.core_device)
    hash(model.available_devices[0])

    model2 = Microscope()
    model2.update_from_core(core)

    assert model == model2


def test_model_from_core_focus_direction(tmp_path: Path) -> None:
    core = CMMCorePlus()
    core.loadSystemConfiguration()
    core.setFocusDirection("Z", FocusDirection.TowardSample)

    model = Microscope.create_from_core(core)
    z = model.get_device("Z")
    assert z.focus_direction is FocusDirection.TowardSample
    assert z.labels == ()

    model.save(cfg := tmp_path / "out.cfg")
    assert "FocusDirection,Z,1" in cfg.read_text()


def test_model_saves_every_core_role(tmp_path: Path) -> None:
    """A role set to other than the last-loaded device survives a save/load."""
    core = CMMCorePlus()
    core.loadSystemConfiguration()
    # without a Roles line, MMCore would pick the last loaded XY stage
    core.loadDevice("XY2", "DemoCamera", "DXYStage")
    core.initializeDevice("XY2")
    core.setXYStageDevice("XY")

    Microscope.create_from_core(core).save(cfg := tmp_path / "out.cfg")
    assert "Property,Core,XYStage,XY" in non_empty_lines(cfg)

    core2 = CMMCorePlus()
    core2.loadSystemConfiguration(cfg)
    assert core2.getXYStageDevice() == "XY"


def test_model_from_config() -> None:
    core = CMMCorePlus()
    core.loadSystemConfiguration()
    config = Path(__file__).parent / "local_config.cfg"
    assert Microscope.create_from_config(config).devices


def test_model_from_summary_metadata(tmp_path: Path) -> None:
    core = CMMCorePlus()
    core.loadSystemConfiguration()
    summary = summary_metadata(core)
    model = Microscope.from_summary_metadata(summary)
    dest = tmp_path / "model.cfg"
    model.save(dest)
    core.loadSystemConfiguration(dest)


def non_empty_lines(path: Path) -> list[str]:
    return [
        ln.replace("1.0", "1").replace("0.0", "0")  # normalize floats
        for line in path.read_text().splitlines()
        if (ln := line.strip()) and not ln.startswith("#")
    ]


if not (mm_path := find_micromanager()):
    if avail := [x.path for x in discover_mm()]:
        avail_str = f" Found: {avail}."
    else:
        avail_str = ""
    raise RuntimeError(
        f"Could not find compatible Micro-Manager devices.{avail_str}\n"
        "please run `mmcore install`"
    )


@pytest.mark.parametrize(
    "input_",
    [
        Path(mm_path) / "MMConfig_demo.cfg",  # type: ignore
        Path(__file__).parent / "local_config.cfg",
    ],
)
def test_model_load_and_save(tmp_path: Path, input_: Path):
    output = tmp_path / "MMConfig_demo.cfg"
    scope = Microscope()
    scope.load_config(input_)
    scope.save(output)

    assert output.exists()

    # for now we only assert that the non-empty lines are the same
    # we don't assert order
    assert set(non_empty_lines(input_)) == set(non_empty_lines(output))


def _assert_cfg_matches_core_save(
    core: CMMCorePlus, model: Microscope, tmp_path: Path
) -> None:
    model_out = tmp_path / "model_out.cfg"
    core_out = tmp_path / "core_out.cfg"

    model.save(model_out)
    core.saveSystemConfiguration(str(core_out))

    # MMCore DOES write out default affine transforms and angles...
    # MMStudio doesn't and we don't
    pattern = re.compile(
        r"(PixelSizeAffine,.+,1(?:\.0)?,0(?:\.0)?,0(?:\.0)?,0(?:\.0)?,1(?:\.0)?,0(?:\.0)?"
        r"|PixelSizeAngle_dxdz,.+,0|"
        r"PixelSizeAngle_dydz,.+,0|PixelSizeOptimalZ_Um,.+,0)"
    )
    core_lines = [x for x in non_empty_lines(core_out) if not pattern.match(x)]
    # MMCore only writes the Camera, Shutter and Focus roles, but we write them all
    extra_roles = tuple(
        f"Property,Core,{role}"
        for role in (
            "XYStage",
            "AutoFocus",
            "SLM",
            "Galvo",
            "ImageProcessor",
            "AutoShutter",
        )
    )
    model_lines = [
        x
        for x in non_empty_lines(model_out)
        if not x.startswith(extra_roles) and "1,0,0,0,1,0" not in x
    ]
    assert core_lines == model_lines


def test_model_save_like_core1(tmp_path: Path) -> None:
    core = CMMCorePlus()
    core.loadSystemConfiguration()
    scope = Microscope.create_from_core(core)
    _assert_cfg_matches_core_save(core, scope, tmp_path)


def test_model_saves_pixel_size_angles(tmp_path: Path) -> None:
    core = CMMCorePlus()
    if not hasattr(core, "setPixelSizedxdz"):
        pytest.skip("not in this version of MMCore")
    core.loadSystemConfiguration()
    scope = Microscope.create_from_core(core)
    preset = scope.pixel_size_group.presets["Res10x"]
    preset.angle_dxdz = 0.25
    preset.angle_dydz = 0.5
    preset.optimalz_um = 2.5
    output = tmp_path / "out.cfg"
    scope.save(output)

    core.loadSystemConfiguration(output)
    assert core.getPixelSizedxdz("Res10x") == 0.25
    assert core.getPixelSizedydz("Res10x") == 0.5
    assert core.getPixelSizeOptimalZUm("Res10x") == 2.5


def test_model_reads_pixel_size_angles(tmp_path: Path) -> None:
    core = CMMCorePlus()
    if not hasattr(core, "setPixelSizedxdz"):
        pytest.skip("not in this version of MMCore")
    core.loadSystemConfiguration()
    core.setPixelSizedxdz("Res10x", 0.25)
    core.setPixelSizedydz("Res10x", 0.5)
    core.setPixelSizeOptimalZUm("Res10x", 2.5)
    cfg = tmp_path / "core.cfg"
    core.saveSystemConfiguration(str(cfg))

    from_file = Microscope()
    from_file.load_config(cfg)
    for scope in (Microscope.create_from_core(core), from_file):
        preset = scope.pixel_size_group.presets["Res10x"]
        assert preset.angle_dxdz == 0.25
        assert preset.angle_dydz == 0.5
        assert preset.optimalz_um == 2.5

    core.loadSystemConfiguration()
    from_file.pixel_size_group.apply_to_core(core, then_update=False)
    assert core.getPixelSizedxdz("Res10x") == 0.25
    assert core.getPixelSizedydz("Res10x") == 0.5
    assert core.getPixelSizeOptimalZUm("Res10x") == 2.5


def test_model_save_like_core2(tmp_path: Path) -> None:
    core = CMMCorePlus()
    scope = Microscope.create_from_core(core)
    _assert_cfg_matches_core_save(core, scope, tmp_path)


def test_model_save_like_core3(tmp_path: Path) -> None:
    core = CMMCorePlus()
    # empty configs
    core.defineConfigGroup("TestGroup")
    core.definePixelSizeConfig("PixConf")
    scope = Microscope.create_from_core(core)
    _assert_cfg_matches_core_save(core, scope, tmp_path)


def test_load_errors() -> None:
    model = Microscope()

    with pytest.raises(ValueError, match="Invalid command name"):
        model.load_config("NotACommand,1,2,3,4")
    with pytest.raises(ValueError, match="Expected 3 or 4 arguments, got 6"):
        model.load_config("Property,A,B,C,D,E")
    with pytest.raises(ValueError, match="not an integer"):
        model.load_config("Property,Core,Initialize,NotAnInt")
    model.load_config("Device,Dichroic,DemoCamera,DWheel")  # fine
    with pytest.warns(RuntimeWarning, match="not an integer"):
        model.load_config(
            """
            Device,Dichroic,DemoCamera,DWheel
            Label,Dichroic,NotAnInt,Q505LP
            """
        )
    with pytest.warns(RuntimeWarning, match="'NotAPreset' not found"):
        model.load_config("PixelSize_um,NotAPreset,0.5")
    with pytest.warns(RuntimeWarning, match="Expected a float"):
        model.load_config(
            """
            ConfigPixelSize,Res40x,Objective,Label,Nikon 40X Plan Flueor ELWD
            PixelSize_um,Res40x,NotAFloat
            """
        )
    with pytest.warns(RuntimeWarning, match="'Res10x' not found"):
        model.load_config("PixelSizeAffine,Res10x,1.0,0.0,0.0,0.0,1.1,0.0")
    with pytest.warns(RuntimeWarning, match="Expected 8 arguments, got 5"):
        model.load_config(
            """
            ConfigPixelSize,Res40x,Objective,Label,Nikon 40X Plan Flueor ELWD
            PixelSizeAffine,Res40x,1.0,0.0,0.0
            """
        )
    with pytest.warns(RuntimeWarning, match="Expected 6 floats"):
        model.load_config(
            """
            ConfigPixelSize,Res40x,Objective,Label,Nikon 40X Plan Flueor ELWD
            PixelSizeAffine,Res40x,1.0,0.0,0.0,0.0,1.1,NoFloat
            """
        )
    with pytest.warns(RuntimeWarning, match="Expected a float"):
        model.load_config(
            """
            Device,Shutter,DemoCamera,DShutter
            Delay,Shutter,NotAFloat
            """
        )
    with pytest.warns(RuntimeWarning, match="not a valid FocusDirection"):
        model.load_config(
            """
            Device,Z,DemoCamera,DStage
            FocusDirection,Z,9
            """
        )

    # for now
    with pytest.warns(RuntimeWarning, match="not implemented"):
        model.load_config("Equipment,1,2,3,4")


def test_scope_errs():
    with pytest.raises(ValueError, match="Cannot create a Device with type Core"):
        Device(name="Core", device_type=DeviceType.Core)
    with pytest.raises(ValueError, match="Cannot have CoreDevice in devices list"):
        Microscope(devices=[CoreDevice()])


def test_apply():
    core1 = CMMCorePlus()
    core1.loadSystemConfiguration()
    state1 = core1.getSystemState()
    model = Microscope.create_from_core(core1)
    assert model.get_device("LED Shutter").get_property("State Device").value == "LED"
    assert core1.getProperty("Core", "XYStage") == "XY"

    core2 = CMMCorePlus()
    model.apply_to_core(core2)
    state2 = core2.getSystemState()

    assert core2.getProperty("LED Shutter", "State Device") == "LED"
    assert core2.getProperty("Core", "XYStage") == "XY"
    assert list(state1) == list(state2)  # type: ignore

    core3 = CMMCorePlus()
    model.initialize(core3)
    assert core3.getProperty("Camera", "Binning") == "1"


def test_rich_repr():
    pytest.importorskip("rich")
    from rich import pretty

    core = CMMCorePlus()
    core.loadSystemConfiguration()
    scope = Microscope.create_from_core(core)

    pretty.pretty_repr(scope)


def test_dirty():
    scope = Microscope()
    assert not scope.is_dirty()
    scope.devices.append(Device("name"))
    assert scope.is_dirty()
    scope.mark_clean()
    assert not scope.is_dirty()


# SequenceTester is a good example of a device library that only shows a Hub,
# but has peripherals that are visible only after calling initializeDevice
# Ti2 is an example of a library that has multiple hubs... are there better ones?
@pytest.mark.parametrize(
    "lib, hub_adapter", [("SequenceTester", "THub"), ("NikonTi2", "Ti2-E__0")]
)
def test_hubs_with_custom_label(lib: str, hub_adapter: str) -> None:
    """Make sure that calling load_available_devices() on a model after loading
    a hub device under a custom label will find all peripherals when using
    dev.available_peripherals."""
    core = CMMCorePlus()
    model = Microscope()
    hub_label = "RenamedHub"

    try:
        core.loadDevice(hub_label, lib, hub_adapter)
    except Exception:
        pytest.xfail(reason=f"{lib}, {hub_adapter} Not Available")
        return

    core.initializeDevice(hub_label)

    # successful closing of the dialog will have loaded and initialized the device.
    dev = Device.create_from_core(core, name=hub_label)

    model.load_available_devices(core)
    assert model.available_devices
    peripherals = list(dev.available_peripherals(model))
    assert peripherals


def test_peripherals_of_identical_hubs() -> None:
    """Each hub offers its own peripherals, also after being renamed."""
    core = CMMCorePlus()
    for label in ("Hub1", "Hub2"):
        core.loadDevice(label, "DemoCamera", "DHub")
        core.initializeDevice(label)
    model = Microscope.create_from_core(core)

    def peripherals(label: str) -> list[str]:
        hub = model.get_device(label)
        return [dev.adapter_name for dev in hub.available_peripherals(model)]

    for label in ("Hub1", "Hub2"):
        assert peripherals(label) == list(core.getInstalledDevices(label))

    # its label in `model.available_devices` is still the old one
    model.get_device("Hub1").name = "Hub3"
    assert peripherals("Hub3") == list(core.getInstalledDevices("Hub1"))


@pytest.fixture
def model_with_port() -> Microscope:
    """A model read from a file whose hub is declared before its com port.

    "DCam" plays the port, for a pre-init property other than its default.
    """
    port = AvailableDevice(
        library="DemoCamera", adapter_name="DCam", device_type=DeviceType.Serial
    )
    port.name = "COM3"
    model = Microscope()
    model._available_devices = (port,)
    model.load_config(
        """
        Property,Core,Initialize,0
        Device,Hub,DemoCamera,DHub
        Device,COM3,DemoCamera,DCam
        Property,Hub,Port,COM3
        Property,COM3,MaximumExposureMs,5000
        Property,Core,Initialize,1
        """
    )
    return model


def test_assigned_com_port_in_model(model_with_port: Microscope) -> None:
    """The port of the model is the one in use, not the available one."""
    hub, port = model_with_port.devices
    assert list(model_with_port.assigned_com_ports.items()) == [(port, hub)]

    model_with_port.devices.remove(port)
    (available,) = model_with_port.available_devices
    assert list(model_with_port.assigned_com_ports.items()) == [(available, hub)]


@pytest.mark.parametrize("initialize", [True, False])
def test_save_assigned_com_port(
    model_with_port: Microscope, tmp_path: Path, initialize: bool
) -> None:
    """It's saved once, or MMCore fails to load the file, and with its settings."""
    core = CMMCorePlus()
    if initialize:
        hub = model_with_port.get_device("Hub")
        # reading it from the core would drop the port, which DHub doesn't have
        with patch.object(hub, "update_from_core"):
            model_with_port.initialize(core)

    dest = tmp_path / "com_port.cfg"
    model_with_port.save(dest)
    lines = dest.read_text().splitlines()
    devices = [line for line in lines if line.startswith("Device,")]
    assert devices == ["Device,COM3,DemoCamera,DCam", "Device,Hub,DemoCamera,DHub"]
    (exposure,) = (line for line in lines if "MaximumExposureMs" in line)
    assert float(exposure.split(",")[-1]) == 5000
    assert "Property,Hub,Port,COM3" in lines


def test_initialize_assigned_com_port(model_with_port: Microscope) -> None:
    """It's initialized once, with its settings, before the device that uses it."""
    core = CMMCorePlus()
    with patch.object(core, "initializeDevice", wraps=core.initializeDevice) as mock:
        model_with_port.initialize(core)
    assert [call.args[0] for call in mock.call_args_list] == ["COM3", "Hub"]
    assert float(core.getProperty("COM3", "MaximumExposureMs")) == 5000
