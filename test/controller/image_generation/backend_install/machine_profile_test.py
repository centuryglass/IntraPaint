"""Tests machine profile detection over canned command output and file text, running no real command."""
import subprocess
from pathlib import Path

from intrapaint.controller.image_generation.backend_install.machine_profile import CommandResult, GpuInfo, \
    GpuVendor, MachineProfile, OperatingSystem, Platform, normalize_arch, parse_nvidia_smi, parse_rocminfo, \
    parse_windows_video_controllers, resolve_binary
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.backend_install.fake_machine import BIN_DIR, NVIDIA_MALFORMED, NVIDIA_ONE, \
    NVIDIA_TWO, ROCMINFO, WINDOWS_LIST, WINDOWS_ONE_AMD, WORK_DIR, CommandOutput, FakeMachine, vendor_file


class MachineProfileTest(IntraPaintTestCase):
    """Covers each probe and how detection combines them."""

    def test_normalize_arch(self) -> None:
        """Each OS's names for the two supported architectures normalize; others are lowercased."""
        for machine, expected in (('AMD64', 'x86_64'), ('x86_64', 'x86_64'), ('arm64', 'aarch64'),
                                  ('ARM64', 'aarch64'), ('aarch64', 'aarch64'), ('i686', 'i686'),
                                  ('RISCV64', 'riscv64')):
            self.assertEqual(normalize_arch(machine), expected, machine)

    def test_platform(self) -> None:
        """A profile's platform is its OS and architecture, or None for any other pair."""
        self.assertEqual(MachineProfile(OperatingSystem.LINUX, 'aarch64', ()).platform, Platform.LINUX_AARCH64)
        self.assertEqual(MachineProfile(OperatingSystem.WINDOWS, 'x86_64', ()).platform, Platform.WINDOWS_X86_64)
        self.assertIsNone(MachineProfile(OperatingSystem.MACOS, 'x86_64', ()).platform)
        self.assertIsNone(MachineProfile(OperatingSystem.WINDOWS, 'aarch64', ()).platform)
        self.assertIsNone(MachineProfile(None, 'x86_64', ()).platform)

    def test_parse_nvidia_smi(self) -> None:
        """One GPU per line; lines without a name and dotted driver version are skipped."""
        self.assertEqual(parse_nvidia_smi(NVIDIA_ONE),
                         [GpuInfo(GpuVendor.NVIDIA, 'NVIDIA GeForce RTX 4090', '560.35.03')])
        self.assertEqual([gpu.name for gpu in parse_nvidia_smi(NVIDIA_TWO)],
                         ['NVIDIA GeForce RTX 3060', 'NVIDIA RTX A4000'])
        self.assertEqual(parse_nvidia_smi(NVIDIA_MALFORMED), [])
        self.assertEqual(parse_nvidia_smi('GPU, [N/A]\n'), [])
        self.assertEqual(parse_nvidia_smi(''), [])

    def test_parse_rocminfo(self) -> None:
        """Only gfx agents count, named by their marketing name."""
        self.assertEqual(parse_rocminfo(ROCMINFO), [GpuInfo(GpuVendor.AMD, 'Radeon RX 7900 XTX', None)])
        self.assertEqual(parse_rocminfo('ROCk module is NOT loaded, possibly no GPU devices\n'), [])

    def test_parse_windows_video_controllers(self) -> None:
        """A single object and a list both parse, and only AMD adapters count."""
        self.assertEqual(parse_windows_video_controllers(WINDOWS_ONE_AMD),
                         [GpuInfo(GpuVendor.AMD, 'AMD Radeon RX 6800', '31.0.24027.1012')])
        self.assertEqual(parse_windows_video_controllers(WINDOWS_LIST),
                         [GpuInfo(GpuVendor.AMD, 'AMD Radeon RX 7600', '31.0.24033.1003')])
        self.assertEqual(parse_windows_video_controllers(''), [])
        self.assertEqual(parse_windows_video_controllers('not json'), [])
        self.assertEqual(parse_windows_video_controllers('[1, "two", null]'), [])

    def test_linux_nvidia(self) -> None:
        """nvidia-smi output adds one GPU per line, run by absolute path with a timeout."""
        fake = FakeMachine('Linux', 'x86_64', {'nvidia-smi': NVIDIA_TWO})
        profile = fake.detect()
        self.assertEqual(profile.os, OperatingSystem.LINUX)
        self.assertEqual(profile.platform, Platform.LINUX_X86_64)
        self.assertEqual([gpu.vendor for gpu in profile.gpus], [GpuVendor.NVIDIA, GpuVendor.NVIDIA])
        self.assertEqual(fake.commands[0][0], str(BIN_DIR / 'nvidia-smi'))

    def test_failed_probes_yield_no_gpu(self) -> None:
        """An absent binary, a non-zero exit, a timeout, an OS error and malformed output each add nothing."""
        for nvidia_output in (None, CommandResult(9, NVIDIA_ONE),
                              subprocess.TimeoutExpired('nvidia-smi', 10), PermissionError('denied'),
                              NVIDIA_MALFORMED):
            outputs: dict[str, CommandOutput] = {} if nvidia_output is None else {'nvidia-smi': nvidia_output}
            profile = FakeMachine('Linux', 'x86_64', outputs).detect()
            self.assertEqual(profile.gpus, (), repr(nvidia_output))

    def test_linux_rocminfo(self) -> None:
        """rocminfo names AMD GPUs, and the sysfs fallback isn't read when it finds one."""
        fake = FakeMachine('Linux', 'x86_64', {'rocminfo': ROCMINFO}, files={vendor_file(0): '0x1002\n'})
        self.assertEqual(fake.detect().gpus, (GpuInfo(GpuVendor.AMD, 'Radeon RX 7900 XTX', None),))

    def test_linux_sysfs_fallback(self) -> None:
        """Without rocminfo, or with rocminfo output naming no GPU, an AMD PCI vendor file adds an unnamed GPU."""
        files = {vendor_file(0): '0x8086\n', vendor_file(1): '0x1002\n'}
        for outputs in ({}, {'rocminfo': 'malformed'}, {'rocminfo': CommandResult(1, '')}):
            profile = FakeMachine('Linux', 'x86_64', outputs, files=files).detect()
            self.assertEqual(profile.gpus, (GpuInfo(GpuVendor.AMD, None, None),), repr(outputs))

    def test_linux_no_gpu(self) -> None:
        """A Linux machine with no probes and no AMD card has no GPUs."""
        profile = FakeMachine('Linux', 'x86_64', files={vendor_file(0): '0x8086\n'}).detect()
        self.assertEqual(profile.gpus, ())

    def test_linux_aarch64(self) -> None:
        """An aarch64 Linux machine with NVIDIA's driver detects both."""
        profile = FakeMachine('Linux', 'aarch64', {'nvidia-smi': NVIDIA_ONE}).detect()
        self.assertEqual(profile.platform, Platform.LINUX_AARCH64)
        self.assertTrue(profile.has_gpu(GpuVendor.NVIDIA))

    def test_windows_amd(self) -> None:
        """Windows reads AMD GPUs from Win32_VideoController and never runs rocminfo."""
        fake = FakeMachine('Windows', 'AMD64', {'powershell': WINDOWS_LIST, 'rocminfo': ROCMINFO})
        profile = fake.detect()
        self.assertEqual(profile.platform, Platform.WINDOWS_X86_64)
        self.assertEqual(profile.gpus, (GpuInfo(GpuVendor.AMD, 'AMD Radeon RX 7600', '31.0.24033.1003'),))
        self.assertNotIn('rocminfo', [Path(command[0]).name for command in fake.commands])

    def test_windows_nvidia(self) -> None:
        """Windows reads NVIDIA GPUs from nvidia-smi."""
        profile = FakeMachine('Windows', 'AMD64', {'nvidia-smi': NVIDIA_ONE}).detect()
        self.assertEqual([gpu.vendor for gpu in profile.gpus], [GpuVendor.NVIDIA])

    def test_windows_arm64(self) -> None:
        """Windows on ARM has no platform."""
        profile = FakeMachine('Windows', 'ARM64').detect()
        self.assertEqual(profile.arch, 'aarch64')
        self.assertIsNone(profile.platform)

    def test_macos_apple_silicon(self) -> None:
        """A native arm64 Mac has an Apple GPU, and runs no probe."""
        fake = FakeMachine('Darwin', 'arm64', {'sysctl': '1\n', 'nvidia-smi': NVIDIA_ONE})
        profile = fake.detect()
        self.assertEqual(profile.platform, Platform.MACOS_AARCH64)
        self.assertEqual(profile.gpus, (GpuInfo(GpuVendor.APPLE, None, None),))
        self.assertEqual(fake.commands, [])

    def test_macos_rosetta(self) -> None:
        """An x86_64 process under Rosetta reports the Mac as aarch64."""
        profile = FakeMachine('Darwin', 'x86_64', {'sysctl': '1\n'}).detect()
        self.assertEqual(profile.arch, 'aarch64')
        self.assertTrue(profile.has_gpu(GpuVendor.APPLE))

    def test_macos_intel(self) -> None:
        """A native Intel Mac stays x86_64 with no GPU, whether sysctl prints 0 or fails."""
        for outputs in ({'sysctl': '0\n'}, {'sysctl': CommandResult(1, '')}, {}):
            profile = FakeMachine('Darwin', 'x86_64', outputs).detect()
            self.assertEqual(profile.arch, 'x86_64', repr(outputs))
            self.assertIsNone(profile.platform)
            self.assertEqual(profile.gpus, ())

    def test_unknown_os(self) -> None:
        """An unrecognized OS has no OS, no platform and no GPU probes."""
        fake = FakeMachine('FreeBSD', 'amd64', {'nvidia-smi': NVIDIA_ONE})
        profile = fake.detect()
        self.assertIsNone(profile.os)
        self.assertIsNone(profile.platform)
        self.assertEqual(fake.commands, [])

    def test_binary_in_working_directory_not_run(self) -> None:
        """A probe binary found only in the working directory is skipped."""
        fake = FakeMachine('Windows', 'AMD64', {'nvidia-smi': NVIDIA_ONE}, cwd_binaries=['nvidia-smi'])
        self.assertEqual(fake.detect().gpus, ())
        self.assertEqual(fake.commands, [])

    def test_resolve_binary(self) -> None:
        """Absolute matches outside the working directory resolve; relative and working-directory matches don't."""
        self.assertEqual(resolve_binary('tool', lambda name: str(BIN_DIR / name), lambda: WORK_DIR),
                         str(BIN_DIR / 'tool'))
        self.assertIsNone(resolve_binary('tool', lambda name: str(WORK_DIR / name), lambda: WORK_DIR))
        self.assertIsNone(resolve_binary('tool', lambda name: f'.{Path("/").anchor or "/"}{name}', lambda: WORK_DIR))
        self.assertIsNone(resolve_binary('tool', lambda name: None, lambda: WORK_DIR))
