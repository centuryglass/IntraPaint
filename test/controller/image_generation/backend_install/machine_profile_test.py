"""Tests machine profile detection over canned command output and file text, running no real command."""
import subprocess
from pathlib import Path

from intrapaint.controller.image_generation.backend_install.machine_profile import MEMINFO_PATH, MIB, \
    WINDOWS_QW_MEMORY_SIZE, CommandResult, GpuInfo, GpuVendor, MachineProfile, OperatingSystem, Platform, \
    normalize_arch, parse_byte_count, parse_meminfo_total, parse_nvidia_smi, parse_rocminfo, parse_windows_ram, \
    parse_windows_video_controllers, resolve_binary
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.backend_install.fake_machine import BIN_DIR, GIB, MEMINFO, MEMINFO_BYTES, \
    NVIDIA_MALFORMED, NVIDIA_ONE, NVIDIA_TWO, ROCMINFO, ROCMINFO_VRAM, WINDOWS_LIST, WINDOWS_ONE_AMD, WORK_DIR, \
    CommandOutput, FakeMachine, vendor_file, vram_file

RX_6700_XT = GpuInfo(GpuVendor.AMD, 'AMD Radeon RX 6700 XT', None, ROCMINFO_VRAM)
RX_7600 = GpuInfo(GpuVendor.AMD, 'AMD Radeon RX 7600', '31.0.24033.1003', 8573157376)


def _windows_output(controllers: str, adapters: str, ram: str = 'null') -> str:
    return f'{{"controllers": {controllers}, "adapters": {adapters}, "ram": {ram}}}'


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
        """One GPU per line with its memory in MiB; lines without a name, dotted driver version and memory field are
        skipped."""
        self.assertEqual(parse_nvidia_smi(NVIDIA_ONE),
                         [GpuInfo(GpuVendor.NVIDIA, 'NVIDIA GeForce RTX 4090', '560.35.03', 24564 * MIB)])
        self.assertEqual([(gpu.name, gpu.vram_bytes) for gpu in parse_nvidia_smi(NVIDIA_TWO)],
                         [('NVIDIA GeForce RTX 3060', 12 * GIB), ('NVIDIA RTX A4000', 16376 * MIB)])
        self.assertEqual(parse_nvidia_smi(NVIDIA_MALFORMED), [])
        self.assertEqual(parse_nvidia_smi('GPU, [N/A]\n'), [])
        self.assertEqual(parse_nvidia_smi('GPU, 560.35.03\n'), [])
        self.assertEqual(parse_nvidia_smi(''), [])

    def test_parse_nvidia_smi_unknown_memory(self) -> None:
        """A memory field that isn't a number keeps the GPU with unknown VRAM."""
        for memory in ('[N/A]', 'N/A', '', '-1'):
            self.assertEqual(parse_nvidia_smi(f'NVIDIA GeForce RTX 4090, 560.35.03, {memory}\n'),
                             [GpuInfo(GpuVendor.NVIDIA, 'NVIDIA GeForce RTX 4090', '560.35.03')], memory)

    def test_parse_nvidia_smi_comma_in_name(self) -> None:
        """A comma in a GPU's name stays in the name."""
        self.assertEqual(parse_nvidia_smi('Quadro, Custom, 551.86, 8192\n'),
                         [GpuInfo(GpuVendor.NVIDIA, 'Quadro, Custom', '551.86', 8 * GIB)])

    def test_parse_rocminfo(self) -> None:
        """Only gfx agents count, named by their marketing name, with their first GLOBAL pool as VRAM."""
        self.assertEqual(parse_rocminfo(ROCMINFO), [RX_6700_XT])
        self.assertEqual(parse_rocminfo('ROCk module is NOT loaded, possibly no GPU devices\n'), [])

    def test_parse_rocminfo_without_global_pool(self) -> None:
        """An agent with no GLOBAL pool has unknown VRAM, and never takes the CPU agent's pool."""
        group_only = ROCMINFO.replace('GLOBAL; FLAGS: COARSE GRAINED', 'GROUP') \
            .replace('GLOBAL; FLAGS: EXTENDED FINE GRAINED', 'GROUP')
        no_pools = '\n'.join(line for line in ROCMINFO.splitlines() if 'Size:' not in line)
        bad_size = ROCMINFO.replace('12566528(0xbfc000) KB', 'lots', 1)
        for output in (group_only, no_pools):
            self.assertEqual(parse_rocminfo(output), [GpuInfo(GpuVendor.AMD, 'AMD Radeon RX 6700 XT', None)])
        # The unparseable first pool is skipped, and the next GLOBAL pool's size is used:
        self.assertEqual(parse_rocminfo(bad_size), [RX_6700_XT])

    def test_parse_windows_video_controllers(self) -> None:
        """Only AMD controllers count, with the VRAM of the adapter that has their name."""
        self.assertEqual(parse_windows_video_controllers(WINDOWS_ONE_AMD),
                         [GpuInfo(GpuVendor.AMD, 'AMD Radeon RX 6800', '31.0.24027.1012', 17163091968)])
        self.assertEqual(parse_windows_video_controllers(WINDOWS_LIST), [RX_7600])
        self.assertEqual(parse_windows_video_controllers(''), [])
        self.assertEqual(parse_windows_video_controllers('not json'), [])
        self.assertEqual(parse_windows_video_controllers('[1, "two", null]'), [])
        self.assertEqual(parse_windows_video_controllers(_windows_output('[1, "two", null]', '[]')), [])

    def test_parse_windows_video_controllers_shapes(self) -> None:
        """A lone controller or adapter object parses like a one-item list, as does PowerShell 5.1's wrapped array."""
        controller = '{"Name": "AMD Radeon RX 7600", "AdapterCompatibility": "AMD", "DriverVersion": "31.0.24033.1003"}'
        adapter = f'{{"DriverDesc": "AMD Radeon RX 7600", "{WINDOWS_QW_MEMORY_SIZE}": 8573157376}}'
        for output in (_windows_output(controller, adapter),
                       _windows_output(f'{{"value": [{controller}], "Count": 1}}',
                                       f'{{"value": [{adapter}], "Count": 1}}')):
            self.assertEqual(parse_windows_video_controllers(output), [RX_7600], output)

    def test_parse_windows_video_controllers_unknown_vram(self) -> None:
        """A controller without a matching adapter, or whose adapter has no usable memory size, has unknown VRAM."""
        controller = '[{"Name": "AMD Radeon RX 7600", "AdapterCompatibility": "AMD", "DriverVersion": "1.0"}]'
        unknown = [GpuInfo(GpuVendor.AMD, 'AMD Radeon RX 7600', '1.0')]
        for adapters in ('[]', 'null', '[{"DriverDesc": "AMD Radeon RX 6800", "%s": 8573157376}]',
                         '[{"DriverDesc": "AMD Radeon RX 7600", "%s": null}]',
                         '[{"DriverDesc": "AMD Radeon RX 7600", "%s": "8 GB"}]',
                         '[{"DriverDesc": "AMD Radeon RX 7600", "%s": true}]',
                         '[{"DriverDesc": "AMD Radeon RX 7600", "%s": 0}]',
                         '[{"DriverDesc": "AMD Radeon RX 7600"}]'):
            adapters = adapters.replace('%s', WINDOWS_QW_MEMORY_SIZE)
            self.assertEqual(parse_windows_video_controllers(_windows_output(controller, adapters)), unknown,
                             adapters)
        self.assertEqual(parse_windows_video_controllers(f'{{"controllers": {controller}}}'), unknown)

    def test_parse_windows_ram(self) -> None:
        """RAM is the output's positive integer `ram`, or None."""
        self.assertEqual(parse_windows_ram(WINDOWS_ONE_AMD), 32 * GIB)
        for output in (_windows_output('[]', '[]'), _windows_output('[]', '[]', '"32 GB"'),
                       _windows_output('[]', '[]', '0'), _windows_output('[]', '[]', 'false'), '{}', '[]', '',
                       'not json'):
            self.assertIsNone(parse_windows_ram(output), output)

    def test_parse_meminfo_total(self) -> None:
        """MemTotal converts from kB to bytes; text without it gives None."""
        self.assertEqual(parse_meminfo_total(MEMINFO), MEMINFO_BYTES)
        for meminfo in ('', 'MemFree:        12345678 kB\n', 'MemTotal:       lots kB\n', 'MemTotal: 1024\n'):
            self.assertIsNone(parse_meminfo_total(meminfo), meminfo)

    def test_parse_byte_count(self) -> None:
        """A lone positive integer parses; anything else gives None."""
        self.assertEqual(parse_byte_count('17179869184\n'), 16 * GIB)
        for text in ('', '0', '-1', '16 GB', '1.5', 'unknown'):
            self.assertIsNone(parse_byte_count(text), text)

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

    def test_linux_nvidia_memory(self) -> None:
        """A Linux NVIDIA machine reads VRAM from nvidia-smi and RAM from /proc/meminfo."""
        profile = FakeMachine('Linux', 'x86_64', {'nvidia-smi': NVIDIA_ONE}, files={MEMINFO_PATH: MEMINFO}).detect()
        self.assertEqual(profile.ram_bytes, MEMINFO_BYTES)
        self.assertEqual([gpu.vram_bytes for gpu in profile.gpus], [24564 * MIB])

    def test_linux_rocminfo(self) -> None:
        """rocminfo names AMD GPUs with their VRAM, and the sysfs fallback isn't read when it finds one."""
        fake = FakeMachine('Linux', 'x86_64', {'rocminfo': ROCMINFO},
                           files={vendor_file(0): '0x1002\n', vram_file(0): '1024\n', MEMINFO_PATH: MEMINFO})
        profile = fake.detect()
        self.assertEqual(profile.gpus, (RX_6700_XT,))
        self.assertEqual(profile.ram_bytes, MEMINFO_BYTES)

    def test_linux_sysfs_fallback(self) -> None:
        """Without rocminfo, or with rocminfo output naming no GPU, an AMD PCI vendor file adds an unnamed GPU with
        the VRAM beside it."""
        files = {vendor_file(0): '0x8086\n', vram_file(0): '1024\n', vendor_file(1): '0x1002\n',
                 vram_file(1): '17163091968\n'}
        for outputs in ({}, {'rocminfo': 'malformed'}, {'rocminfo': CommandResult(1, '')}):
            profile = FakeMachine('Linux', 'x86_64', outputs, files=files).detect()
            self.assertEqual(profile.gpus, (GpuInfo(GpuVendor.AMD, None, None, 17163091968),), repr(outputs))

    def test_linux_sysfs_unknown_vram(self) -> None:
        """An AMD card without a readable or parseable VRAM file has unknown VRAM."""
        for vram_files in ({}, {vram_file(0): 'unknown\n'}, {vram_file(0): ''}):
            files = {vendor_file(0): '0x1002\n', **vram_files}
            profile = FakeMachine('Linux', 'x86_64', files=files).detect()
            self.assertEqual(profile.gpus, (GpuInfo(GpuVendor.AMD, None, None),), repr(vram_files))

    def test_linux_memory_probes_fail(self) -> None:
        """When every memory probe fails, the GPUs are still detected, with unknown memory."""
        nvidia = 'NVIDIA GeForce RTX 4090, 560.35.03, [N/A]\n'
        profile = FakeMachine('Linux', 'x86_64', {'nvidia-smi': nvidia},
                              files={vendor_file(1): '0x1002\n', MEMINFO_PATH: 'garbage'}).detect()
        self.assertEqual(profile.gpus, (GpuInfo(GpuVendor.NVIDIA, 'NVIDIA GeForce RTX 4090', '560.35.03'),
                                        GpuInfo(GpuVendor.AMD, None, None)))
        self.assertIsNone(profile.ram_bytes)
        self.assertIsNone(FakeMachine('Linux', 'x86_64').detect().ram_bytes)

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
        """Windows reads AMD GPUs and RAM from one PowerShell call, and never runs rocminfo."""
        fake = FakeMachine('Windows', 'AMD64', {'powershell': WINDOWS_LIST, 'rocminfo': ROCMINFO})
        profile = fake.detect()
        self.assertEqual(profile.platform, Platform.WINDOWS_X86_64)
        self.assertEqual(profile.gpus, (RX_7600,))
        self.assertEqual(profile.ram_bytes, 64 * GIB)
        self.assertEqual([Path(command[0]).name for command in fake.commands], ['powershell'])

    def test_windows_nvidia(self) -> None:
        """Windows reads NVIDIA GPUs and their VRAM from nvidia-smi, alongside AMD GPUs from PowerShell."""
        profile = FakeMachine('Windows', 'AMD64', {'nvidia-smi': NVIDIA_ONE, 'powershell': WINDOWS_LIST}).detect()
        self.assertEqual([(gpu.vendor, gpu.vram_bytes) for gpu in profile.gpus],
                         [(GpuVendor.NVIDIA, 24564 * MIB), (GpuVendor.AMD, RX_7600.vram_bytes)])

    def test_windows_powershell_fails(self) -> None:
        """A failed or unparseable PowerShell call leaves RAM unknown and keeps nvidia-smi's GPUs."""
        for powershell in (CommandResult(1, WINDOWS_LIST), 'not json', OSError('blocked')):
            profile = FakeMachine('Windows', 'AMD64', {'nvidia-smi': NVIDIA_ONE, 'powershell': powershell}).detect()
            self.assertIsNone(profile.ram_bytes, repr(powershell))
            self.assertEqual([gpu.vendor for gpu in profile.gpus], [GpuVendor.NVIDIA], repr(powershell))

    def test_windows_arm64(self) -> None:
        """Windows on ARM has no platform."""
        profile = FakeMachine('Windows', 'ARM64').detect()
        self.assertEqual(profile.arch, 'aarch64')
        self.assertIsNone(profile.platform)

    def test_macos_apple_silicon(self) -> None:
        """A native arm64 Mac has an Apple GPU that shares system RAM, read from sysctl hw.memsize."""
        fake = FakeMachine('Darwin', 'arm64', {'sysctl hw.memsize': '17179869184\n', 'nvidia-smi': NVIDIA_ONE})
        profile = fake.detect()
        self.assertEqual(profile.platform, Platform.MACOS_AARCH64)
        self.assertEqual(profile.gpus, (GpuInfo(GpuVendor.APPLE, None, None, shared_memory=True),))
        self.assertEqual(profile.ram_bytes, 16 * GIB)
        self.assertEqual(fake.commands, [[str(BIN_DIR / 'sysctl'), '-n', 'hw.memsize']])

    def test_macos_memsize_fails(self) -> None:
        """A failed or unparseable hw.memsize leaves RAM unknown and keeps the Apple GPU."""
        for memsize in (CommandResult(1, '17179869184\n'), 'unknown\n', PermissionError('denied')):
            profile = FakeMachine('Darwin', 'arm64', {'sysctl hw.memsize': memsize}).detect()
            self.assertIsNone(profile.ram_bytes, repr(memsize))
            self.assertTrue(profile.has_gpu(GpuVendor.APPLE), repr(memsize))

    def test_macos_rosetta(self) -> None:
        """An x86_64 process under Rosetta reports the Mac as aarch64."""
        profile = FakeMachine('Darwin', 'x86_64', {'sysctl sysctl.proc_translated': '1\n',
                                                   'sysctl hw.memsize': '8589934592\n'}).detect()
        self.assertEqual(profile.arch, 'aarch64')
        self.assertTrue(profile.has_gpu(GpuVendor.APPLE))
        self.assertEqual(profile.ram_bytes, 8 * GIB)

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
