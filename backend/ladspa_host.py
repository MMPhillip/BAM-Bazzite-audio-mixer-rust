"""Isolated *offline* LADSPA mono/stereo host, never part of the live PipeWire graph.

LADSPA plugins with mono or stereo input/output are supported. Stereo files
can use two independent mono instances for mono effects; native stereo effects
use a single stereo instance. Controls are mapped by numeric LADSPA port index. The plugin
library runs in a disposable child process, NOT in the BAM API process.
This is crash isolation, not an operating-system security sandbox. Use only
trusted Linux plugins. No automatic route/volume/plugin state changes.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
from pathlib import Path
import resource
import struct
import subprocess
import sys
import tempfile
import wave

import plugins

PORT_INPUT = 1
PORT_OUTPUT = 2
PORT_CONTROL = 4
PORT_AUDIO = 8
MAX_DURATION = 10.0
MAX_SAMPLES = 192000 * 10
MAX_CHANNELS = 2
MAX_CONTROL_PORTS = 16
MAX_INPUT_BYTES = MAX_SAMPLES * MAX_CHANNELS * 2


class HostError(RuntimeError):
    pass


class Descriptor(ctypes.Structure):
    """Binary LADSPA_Descriptor ABI from ladspa.h (Linux)."""


Descriptor._fields_ = [
    ("UniqueID", ctypes.c_ulong),
    ("Label", ctypes.c_char_p),
    ("Properties", ctypes.c_int),
    ("Name", ctypes.c_char_p),
    ("Maker", ctypes.c_char_p),
    ("Copyright", ctypes.c_char_p),
    ("PortCount", ctypes.c_ulong),
    ("PortDescriptors", ctypes.POINTER(ctypes.c_int)),
    ("PortNames", ctypes.POINTER(ctypes.c_char_p)),
    ("PortRangeHints", ctypes.c_void_p),
    ("ImplementationData", ctypes.c_void_p),
    ("instantiate", ctypes.c_void_p),
    ("connect_port", ctypes.c_void_p),
    ("activate", ctypes.c_void_p),
    ("run", ctypes.c_void_p),
    ("run_adding", ctypes.c_void_p),
    ("set_run_adding_gain", ctypes.c_void_p),
    ("deactivate", ctypes.c_void_p),
    ("cleanup", ctypes.c_void_p),
]
DESC_PTR = ctypes.POINTER(Descriptor)
LOAD_DESCRIPTOR = ctypes.CFUNCTYPE(DESC_PTR, ctypes.c_ulong)
INSTANTIATE = ctypes.CFUNCTYPE(ctypes.c_void_p, DESC_PTR, ctypes.c_ulong)
CONNECT = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_ulong,
                           ctypes.POINTER(ctypes.c_float))
RUN = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_ulong)
ACTION = ctypes.CFUNCTYPE(None, ctypes.c_void_p)


def _trusted_catalog_path(plugin_id):
    if not isinstance(plugin_id, str) or not plugin_id.startswith("ladspa:"):
        raise HostError("Somente plugins LADSPA Linux são executáveis nesta etapa")
    catalog = {entry["id"]: entry for entry in plugins.scan()}
    entry = catalog.get(plugin_id)
    if not entry or entry["format"] != "ladspa":
        raise HostError("Plugin não pertence à pasta selecionada")
    path = Path(entry["path"])
    if path.is_symlink() or not path.is_file():
        raise HostError("Plugin é um link ou não existe")
    return path.resolve(strict=True)


def _validated_controls(gain, controls):
    if type(gain) not in (int, float) or not math.isfinite(gain) or not 0 <= gain <= 4:
        raise HostError("Controle de ganho fora de 0..4")
    if controls is None:
        return {}
    if not isinstance(controls, dict) or len(controls) > MAX_CONTROL_PORTS:
        raise HostError("Controles inválidos: esperado objeto de até 16 portas")
    clean = {}
    for port, value in controls.items():
        if type(port) is int:
            index = port  # Already validated by the parent/worker protocol.
        elif isinstance(port, str) and port.isascii() and port.isdecimal():
            index = int(port)
            if str(index) != port:
                raise HostError("ID de porta inválido")
        else:
            raise HostError("ID de porta inválido (usar número decimal como texto)")
        if not 0 <= index < 64:
            raise HostError("ID de porta inválido")
        if type(value) not in (float, int) or not math.isfinite(value) or abs(value) > 10000:
            raise HostError("Parâmetro não finito ou fora do limite de proteção")
        clean[index] = float(value)
    return clean


def _run_native(library, channels, sample_rate, gain, controls=None):
    """Run only inside a child process. A plugin crash cannot crash BAM API.

    channels is a list of equal-length sample arrays (1 or 2). Stereo plugin:
    one 2-in/2-out instance. Mono plugin on stereo: one instance per side.
    """
    if not 1 <= len(channels) <= MAX_CHANNELS:
        raise HostError("Apenas áudio mono ou estéreo")
    count = len(channels[0])
    if not 0 < count <= MAX_SAMPLES or any(len(ch) != count for ch in channels):
        raise HostError("Quantidade de amostras inválida")
    values = _validated_controls(gain, controls)
    cdll = ctypes.CDLL(str(library))
    symbol = getattr(cdll, "ladspa_descriptor", None)
    if symbol is None:
        raise HostError("Biblioteca não exporta ladspa_descriptor")
    symbol.argtypes = [ctypes.c_ulong]
    symbol.restype = DESC_PTR
    desc = symbol(0)
    if not desc:
        raise HostError("Nenhum descritor LADSPA encontrado")
    d = desc.contents
    if d.PortCount > 64 or not d.PortDescriptors:
        raise HostError("Portas LADSPA inválidas")
    if not d.instantiate or not d.connect_port or not d.run or not d.cleanup:
        raise HostError("Callbacks LADSPA obrigatórios ausentes")
    audio_inputs, audio_outputs, control_inputs, control_outputs = [], [], [], []
    for n in range(d.PortCount):
        flags = d.PortDescriptors[n]
        if flags & PORT_AUDIO:
            if flags & PORT_INPUT:
                audio_inputs.append(n)
            if flags & PORT_OUTPUT:
                audio_outputs.append(n)
        elif flags & PORT_CONTROL:
            if flags & PORT_INPUT:
                control_inputs.append(n)
            if flags & PORT_OUTPUT:
                control_outputs.append(n)
        else:
            raise HostError("Tipo de porta LADSPA desconhecido")
    if (len(audio_inputs) not in (1, 2) or len(audio_outputs) != len(audio_inputs)
            or len(control_inputs) > MAX_CONTROL_PORTS):
        raise HostError("Plugin LADSPA deve ter 1 ou 2 entradas e saídas de áudio")
    if any(port not in control_inputs for port in values):
        raise HostError("Controle não corresponde a uma porta de entrada do plugin")
    if len(channels) == 1 and len(audio_inputs) == 2:
        raise HostError("Plugin estéreo requer arquivo WAV estéreo")
    instances = len(channels) if len(audio_inputs) == 1 else 1
    outputs = [None] * len(channels)
    instantiate = INSTANTIATE(d.instantiate)
    connect = CONNECT(d.connect_port)
    for first in range(instances):
        instance = instantiate(desc, sample_rate)
        if not instance:
            raise HostError("Plugin não pôde ser instanciado")
        try:
            first_channel = first if len(audio_inputs) == 1 else 0
            inputs = []
            output_buffers = []
            for idx in range(len(audio_inputs)):
                ch = first_channel + idx
                inp = (ctypes.c_float * count)(*channels[ch])
                out = (ctypes.c_float * count)()
                inputs.append(inp)
                output_buffers.append(out)
                connect(instance, audio_inputs[idx], inp)
                connect(instance, audio_outputs[idx], out)
            # Keep all buffers alive for the duration of run().
            control_buffers = []
            for index, port in enumerate(control_inputs):
                initial = gain if index == 0 else 0.0
                control = ctypes.c_float(values.get(port, initial))
                control_buffers.append(control)
                connect(instance, port, ctypes.byref(control))
            out_controls = []
            for port in control_outputs:
                control = ctypes.c_float()
                out_controls.append(control)
                connect(instance, port, ctypes.byref(control))
            if d.activate:
                ACTION(d.activate)(instance)
            try:
                RUN(d.run)(instance, count)
            finally:
                if d.deactivate:
                    ACTION(d.deactivate)(instance)
            for idx, buf in enumerate(output_buffers):
                result = [float(x) for x in buf]
                if not all(math.isfinite(x) for x in result):
                    raise HostError("DSP retornou valores não finitos")
                outputs[first_channel + idx] = result
        finally:
            ACTION(d.cleanup)(instance)
    return outputs


def _worker(library, rate, frames_count, gain, channels=1, controls=None):
    if os.name != "posix":
        raise HostError("Host LADSPA disponível apenas em Linux")
    # Defense-in-depth only: plugin DLL is still native code with host access.
    resource.setrlimit(resource.RLIMIT_CPU, (6, 7))
    resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    if not (8000 <= rate <= 192000 and 0 < frames_count <= MAX_SAMPLES
            and channels in (1, 2) and frames_count / rate <= MAX_DURATION):
        raise HostError("Formato PCM inválido")
    controls = _validated_controls(gain, controls)
    total = frames_count * channels
    expected = total * 4
    payload = sys.stdin.buffer.read(expected + 1)
    if len(payload) != expected:
        raise HostError("PCM float32 incompleto")
    samples = struct.unpack("<" + "f" * total, payload)
    separated = [samples[ch::channels] for ch in range(channels)]
    processed = _run_native(library, separated, rate, gain, controls)
    if len(processed) != channels or any(len(ch) != frames_count for ch in processed):
        raise HostError("DSP retornou número incorreto de canais/amostras")
    interleaved = [sample for frame in zip(*processed) for sample in frame]
    sys.stdout.buffer.write(struct.pack("<" + "f" * len(interleaved), *interleaved))
    sys.stdout.buffer.flush()
    return 0


def render(plugin_id, infile, outfile, gain=1.0, timeout=8.0, controls=None):
    """Process mono/stereo WAV in a disposable LADSPA child, never live audio.

    Controls map LADSPA input control port indices (as strings) to numeric values.
    No generic default range/scale is claimed for third-party plugins.
    """
    library = _trusted_catalog_path(plugin_id)
    source = Path(infile).expanduser()
    target = Path(outfile).expanduser()
    if not source.is_file() or source.is_symlink():
        raise HostError("Arquivo WAV de entrada não existe ou é um link")
    if source.resolve() == target.resolve() or target.is_symlink() or target.exists():
        raise HostError("Escolha uma saída nova, diferente da entrada, sem sobrescrever arquivos")
    if not target.parent.is_dir():
        raise HostError("Diretório de destino não existe")
    valid_controls = _validated_controls(gain, controls)
    if source.stat().st_size > MAX_INPUT_BYTES + 4096:
        raise HostError("Arquivo de entrada excede o limite offline")
    try:
        with wave.open(str(source), "rb") as audio:
            count = audio.getnframes()
            rate = audio.getframerate()
            channels = audio.getnchannels()
            if (channels not in (1, 2) or audio.getsampwidth() != 2
                    or audio.getcomptype() != "NONE"):
                raise HostError("Use WAV PCM mono/estéreo, 16 bits, sem compressão")
            if (not 8000 <= rate <= 192000 or not 0 < count <= MAX_SAMPLES
                    or count / rate > MAX_DURATION):
                raise HostError("WAV fora dos limites: até 10 segundos, 8–192 kHz")
            raw = audio.readframes(count)
            if len(raw) != count * channels * 2:
                raise HostError("WAV incompleto")
    except (wave.Error, EOFError) as exc:
        raise HostError("WAV inválido") from exc
    total = count * channels
    numbers = struct.unpack("<" + "h" * total, raw)
    data = struct.pack("<" + "f" * total, *(n / 32768.0 for n in numbers))
    cmd = [sys.executable, str(Path(__file__).resolve()), "--worker",
           str(library), str(rate), str(count), str(gain), str(channels),
           json.dumps(valid_controls, separators=(",", ":"))]
    try:
        result = subprocess.run(cmd, input=data, capture_output=True,
                                timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise HostError("Plugin excedeu o prazo e foi encerrado") from exc
    if result.returncode:
        raise HostError("Host LADSPA falhou; entrada e saída ao vivo preservadas: " +
                        result.stderr.decode("utf-8", errors="replace")[-240:])
    if len(result.stdout) != total * 4:
        raise HostError("Host LADSPA devolveu tamanho PCM incorreto")
    values = struct.unpack("<" + "f" * total, result.stdout)
    if any(not math.isfinite(v) for v in values):
        raise HostError("DSP produziu sinal inválido")
    pcm = struct.pack("<" + "h" * total,
                      *(max(-32768, min(32767, round(v * 32768))) for v in values))
    fd, path = tempfile.mkstemp(prefix=".bam-dsp-", suffix=".wav", dir=target.parent)
    try:
        os.close(fd)
        with wave.open(path, "wb") as audio:
            audio.setnchannels(channels)
            audio.setsampwidth(2)
            audio.setframerate(rate)
            audio.writeframes(pcm)
        os.link(path, target)
        return {"output": str(target), "frames": count, "channels": channels,
                "sample_rate": rate, "host": "ladspa-mono-offline" if channels == 1
                else "ladspa-stereo-offline", "live_pipewire_modified": False}
    finally:
        Path(path).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="Host LADSPA offline e isolado")
    parser.add_argument("--worker", nargs=6, metavar=("LIBRARY", "RATE", "FRAMES", "GAIN", "CHANNELS", "CONTROLS_JSON"))
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--plugin")
    parser.add_argument("--input")
    parser.add_argument("--output")
    parser.add_argument("--gain", type=float, default=1.0)
    parser.add_argument("--controls-json", default="{}", help="Mapa JSON de índices LADSPA para valores")
    args = parser.parse_args()
    try:
        if args.worker:
            lib, rate, count, gain, channels, controls = args.worker
            return _worker(lib, int(rate), int(count), float(gain),
                           int(channels), json.loads(controls))
        if not args.render or not args.plugin or not args.input or not args.output:
            parser.error("Use --render --plugin ID --input WAV --output WAV [--gain N]")
        result = render(args.plugin, args.input, args.output, gain=args.gain,
                        controls=json.loads(args.controls_json))
        print("WAV processado isoladamente:", result["output"])
        print("PipeWire/BAM em execução: inalterados")
        return 0
    except (HostError, plugins.PluginError, OSError, ValueError) as exc:
        print("Host LADSPA:", str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
